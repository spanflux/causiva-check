"""The AI step: what happens when the AI account stops answering, and what a check costs.

The Anthropic tests use the real `anthropic` package against a small server on this computer, so nothing leaves it
and nothing is billed. They need the [ai] extra. The claude-cli tests put a stand-in `claude` first on the PATH."""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from causiva_check import check, cli, judge
from causiva_check.check import run
from causiva_check.extract import Claim
from causiva_check.sources import Source

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None

# Error bodies as the API's documentation gives them (platform.claude.com, "Claude API errors" and "Rate limits").
TIER_CAP = (429, {"type": "rate_limit_error", "message":
                  "You have reached your API usage limits: your organization has crossed its monthly API usage "
                  "threshold, set based on your organization's API tier. You will regain access on 2026-09-01 at "
                  "00:00 UTC.", "details": {"error_code": "enforced_spend_limit_reached"}})
OWN_LIMIT = (400, {"type": "invalid_request_error", "message":
                   "You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 "
                   "UTC."})
WORKSPACE_LIMIT = (400, {"type": "invalid_request_error", "message":
                         "You have reached your specified workspace API usage limits. You will regain access on "
                         "2027-01-01 at 00:00 UTC."})
NO_CREDIT = (400, {"type": "invalid_request_error", "message":
                   "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to "
                   "upgrade or purchase credits."})
BILLING = (402, {"type": "billing_error", "message": "There is an issue with your payment information."})
BAD_KEY = (401, {"type": "authentication_error", "message": "invalid x-api-key"})
NO_MODEL = (404, {"type": "not_found_error", "message": "model: claude-nothing"})
RATE_LIMIT = (429, {"type": "rate_limit_error", "message": "This request would exceed your organization's rate limit "
                    "of 50 requests per minute."})
SERVER_ERROR = (500, {"type": "api_error", "message": "Internal server error"})

ANSWER = {"evidence": [], "calculation": "", "finding": "The program's own count.", "result": "your_input",
          "no_source_case": ""}

CLAIMS = """The program served 4,812 families in 2024.

The program served 5,377 families in 2025.

The program trained 1,264 teachers in 2025.

The program opened 318 centers in 2025.

Enrollment rose from 200,000 in 2020 to 300,000 in 2024, an increase of 60%.
"""


def answer(tokens=(1000, 200), stop_reason="end_turn", text=None):
    return 200, {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
                 "content": [{"type": "text", "text": json.dumps(ANSWER) if text is None else text}],
                 "stop_reason": stop_reason, "stop_sequence": None,
                 "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1],
                           "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}


class Calls(list):
    """The status of each call, and in .sent what each call asked."""
    def __init__(self):
        super().__init__()
        self.sent = []


@contextlib.contextmanager
def api(*replies):
    """A local stand-in for the API: gives these replies in order, then the last one again. Yields the calls."""
    calls, lock = Calls(), threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            sent = json.loads(self.rfile.read(int(self.headers["content-length"])))
            with lock:
                calls.sent.append(sent)
                status, body = replies[min(len(calls), len(replies) - 1)]
                calls.append(status)
            data = json.dumps(body if status == 200 else {"type": "error", "error": body}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("x-should-retry", "false")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
    env.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}", ANTHROPIC_API_KEY="test")
    try:
        with mock.patch.dict(os.environ, env, clear=True):
            yield calls
    finally:
        server.shutdown()
        server.server_close()


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.doc = self.tmp / "report.txt"
        self.doc.write_text(CLAIMS, encoding="utf-8")

    def check(self, ai="anthropic", **kw):
        return run(str(self.doc), [], cache=self.tmp / "cache", ai=ai, find_sources=False, **kw)

    def command(self, *args, ai="anthropic"):
        """Run the command; returns its exit code, its messages and the record it wrote."""
        out, err = self.tmp / "record.json", io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main([str(self.doc), "--ai", ai, "--no-find-sources", "--cache", str(self.tmp / "cache"),
                             "-o", str(out), *args])
        return code or 0, err.getvalue(), json.loads(out.read_text(encoding="utf-8"))


@unittest.skipIf(anthropic is None, "anthropic not installed")
class ApiErrors(unittest.TestCase):
    def ask(self, *replies):
        with api(*replies):
            return judge.ask_anthropic("a prompt", judge.DEFAULT_MODEL)

    def test_spending_limits_stop_the_ai_step(self):
        for reply in (TIER_CAP, OWN_LIMIT, WORKSPACE_LIMIT):
            with self.subTest(reply[1]["message"][:50]), self.assertRaises(judge.AIStopped) as e:
                self.ask(reply)
            self.assertIn("spending limit", str(e.exception))
            self.assertIn(reply[1]["message"], str(e.exception))    # says when the limit ends

    def test_no_credit_stops_the_ai_step(self):
        for reply in (NO_CREDIT, BILLING):
            with self.subTest(reply[0]), self.assertRaises(judge.AIStopped) as e:
                self.ask(reply)
            self.assertIn(reply[1]["message"], str(e.exception))

    def test_refused_sign_in_stops_the_ai_step(self):
        with self.assertRaises(judge.AIStopped) as e:
            self.ask(BAD_KEY)
        self.assertIn("sign-in", str(e.exception))

    def test_unknown_model_stops_the_ai_step(self):
        with self.assertRaises(judge.AIStopped) as e:
            self.ask(NO_MODEL)
        self.assertIn("claude-nothing", str(e.exception))

    def test_no_sign_in_at_all_stops_the_ai_step(self):
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
            env.update(HOME=home, USERPROFILE=home, ANTHROPIC_BASE_URL="http://127.0.0.1:9")
            with mock.patch.dict(os.environ, env, clear=True), self.assertRaises(judge.AIStopped) as e:
                judge.ask_anthropic("a prompt", judge.DEFAULT_MODEL)
        self.assertIn("ANTHROPIC_API_KEY", str(e.exception))

    def test_a_broken_sign_in_says_what_is_wrong(self):
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
            env.update(HOME=home, USERPROFILE=home, ANTHROPIC_PROFILE="nothere", ANTHROPIC_BASE_URL="http://127.0.0.1:9")
            with mock.patch.dict(os.environ, env, clear=True), self.assertRaises(judge.AIStopped) as e:
                judge.ask_anthropic("a prompt", judge.DEFAULT_MODEL)
        self.assertIn("nothere", str(e.exception))

    def test_passing_errors_fail_one_claim_only(self):
        for reply in (RATE_LIMIT, SERVER_ERROR):
            with self.subTest(reply[0]), self.assertRaises(judge.JudgeError) as e:
                self.ask(reply)
            self.assertNotIsInstance(e.exception, judge.AIStopped)


@unittest.skipIf(anthropic is None, "anthropic not installed")
class HowHardItThinks(unittest.TestCase):
    """Left alone, the model answers most claims without thinking and gets many of them wrong (27 of 42 known cases
    against 35), so every call says how hard to think, in the terms its model accepts."""
    def asked(self, model):
        with api(answer()) as calls:
            judge.ask_anthropic("x", model)
        sent = calls.sent[0]
        return sent.get("thinking"), sent["output_config"].get("effort")

    def test_current_models_think_hard(self):
        for model in ("claude-sonnet-5-5", "claude-sonnet-5-6", "claude-opus-5-6", "claude-opus-4-8", "claude-fable-5-2",
                      "claude-haiku-5-5", "claude-sonnet-5"):
            self.assertEqual(self.asked(model), ({"type": "adaptive"}, "xhigh"), model)

    def test_models_without_that_level_get_the_highest_everyday_one(self):
        for model in ("claude-sonnet-4-6", "claude-opus-4-6"):
            self.assertEqual(self.asked(model), ({"type": "adaptive"}, "high"), model)

    def test_older_and_unknown_models_are_asked_plainly(self):
        for model in ("claude-haiku-4-5", "claude-haiku-4-5-20251001", "claude-sonnet-4-20250514",
                      "claude-3-5-sonnet-20241022", "my-own-model"):
            self.assertEqual(self.asked(model), (None, None), model)


SMALL = "Annual count. The program served 4,812 families in 2024 and 5,377 families in 2025. " * 40
LARGE = [f"Chapter {i}. Background on the program and its families, part {i}. " * 60 for i in range(1, 12)]


@unittest.skipIf(anthropic is None, "anthropic not installed")
class SourceTextIsSentOnce(Folder):
    """A short source is shown whole to every claim. It goes in a part of its own that the API keeps, so each claim
    after the first pays the lower price for it."""
    def setUp(self):
        super().setUp()
        self.small = self.tmp / "count.txt"
        self.small.write_text(SMALL, encoding="utf-8")
        self.large = self.tmp / "handbook.txt"
        self.large.write_text("\n".join(LARGE), encoding="utf-8")

    def asked(self, *sources, replies=(answer(),), **kw):
        with api(*replies) as calls:
            self.rec, _ = run(str(self.doc), [str(s) for s in sources], cache=self.tmp / "cache", ai="anthropic",
                              find_sources=False, **kw)
        return [c["messages"][0]["content"] for c in calls.sent]

    def test_a_short_source_goes_in_a_part_of_its_own(self):
        asked = self.asked(self.small)
        self.assertGreater(len(asked), 1)
        for content in asked:
            source, claim = content
            self.assertIn("Annual count.", source["text"])
            self.assertEqual(source["cache_control"], {"type": "ephemeral"})
            self.assertNotIn("The claim (document page", source["text"])
            self.assertIn("The claim (document page", claim["text"])
            self.assertNotIn("Annual count.", claim["text"])
            self.assertNotIn("cache_control", claim)
        self.assertEqual(len({c[0]["text"] for c in asked}), 1)      # the same words each time, or nothing is reused

    def test_passages_picked_for_one_claim_stay_with_that_claim(self):
        for content in self.asked(self.small, self.large):
            source, claim = content
            self.assertNotIn("Chapter", source["text"])
            self.assertIn("Chapter", claim["text"])

    def test_without_a_short_source_the_question_is_as_before(self):
        for content in self.asked(self.large):
            self.assertIsInstance(content, str)
            self.assertLess(content.index("The claim (document page"), content.index("Passages from the sources:\n[S1"))
        for content in self.asked():
            self.assertIsInstance(content, str)
            self.assertIn("No other sources were given.", content)

    def test_claude_code_gets_the_same_words(self):
        seen = []
        with mock.patch.object(judge.subprocess, "run", side_effect=lambda cmd, input, **kw: seen.append(input) or
                               mock.Mock(stdout=json.dumps({"structured_output": ANSWER, "total_cost_usd": 0}), stderr="")):
            run(str(self.doc), [str(self.small)], cache=self.tmp / "cache", ai="claude-cli", find_sources=False)
        self.assertTrue(seen)
        for words in seen:
            self.assertEqual((words.count("The claim (document page"), words.count("[S1 page 1]")), (1, 1))

    def overlap(self, *replies):
        """Ask about 8 claims at once; returns how many calls were under way when each call came in."""
        busy, seen, lock, real = [0], [], threading.Lock(), judge._call_anthropic

        def slow(*a, **k):
            with lock:
                busy[0] += 1
                seen.append(busy[0])
            try:
                time.sleep(0.15)
                return real(*a, **k)
            finally:
                with lock:
                    busy[0] -= 1
        doc = judge_source("D", "document", [CLAIMS])
        source = judge_source("S1", "file", [SMALL])
        claims = [Claim(f"c{i}", "number", f"The program served 4,8{i:02d} families in 2024.", 1) for i in range(8)]
        with api(*replies), mock.patch.object(judge, "_call_anthropic", slow), ThreadPoolExecutor(8) as ex:
            out = list(ex.map(lambda c: outcome(c, doc, [doc, source]), claims))
        return seen, out

    def test_the_first_claim_writes_the_source_and_the_rest_reuse_it(self):
        seen, out = self.overlap(answer())
        self.assertEqual(seen[0], 1)
        self.assertEqual(sorted(seen)[:2], [1, 1])       # the second call came in after the first had ended
        self.assertGreater(max(seen), 3)                 # and the others went on side by side
        self.assertEqual(out, ["your_input"] * 8)

    def test_a_failed_first_call_holds_nobody_up(self):
        seen, out = self.overlap(SERVER_ERROR, answer())
        self.assertEqual(sorted(out), ["failed"] + ["your_input"] * 7)


def judge_source(sid, kind, pages):
    return Source(id=sid, kind=kind, pages=pages, title=sid)


def outcome(claim, doc, sources):
    try:
        r, _, _ = judge.judge(claim, doc, sources, backend="anthropic")
    except judge.JudgeError:
        return "failed"
    return r["result"] if r else "undecided"


@unittest.skipIf(anthropic is None, "anthropic not installed")
class RunStops(Folder):
    def test_results_before_the_limit_are_kept(self):
        with api(answer(), answer(), OWN_LIMIT) as calls:
            rec, _ = self.check()
        self.assertEqual(len(calls), 3)     # nothing is sent once the limit is reached
        self.assertEqual([c["text"][:25] for c in rec["claims"] if c["method"] == "judged"],
                         ["The program served 4,812 ", "The program served 5,377 "])
        self.assertEqual(len(rec["not_checked"]), 2)
        for c in rec["not_checked"]:
            self.assertIn("regain access on 2027-01-01", c["note"])
        self.assertIn("regain access on 2027-01-01", rec["coverage"]["ai_stopped"])

    def test_the_exact_rules_go_on_after_the_limit(self):
        with api(OWN_LIMIT):
            rec, _ = self.check()
        self.assertEqual([(c["result"], c["method"]) for c in rec["claims"]], [("doesnt_match", "exact")])

    def test_parallel_checks_stop_too(self):
        with api(answer(), OWN_LIMIT):
            rec, _ = self.check(workers=4)
        self.assertEqual(len(rec["claims"]) + len(rec["not_checked"]), 5)
        self.assertEqual(len(rec["not_checked"]), 3)
        self.assertIn("ai_stopped", rec["coverage"])

    def test_parallel_checks_end_when_the_first_call_hits_the_limit(self):
        with api(OWN_LIMIT) as calls:
            rec, _ = self.check(workers=4)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(rec["not_checked"]), 4)

    def test_one_server_error_does_not_stop_the_check(self):
        with api(SERVER_ERROR, answer()) as calls:
            rec, _ = self.check()
        self.assertEqual(len(calls), 5)      # the claim a rule decided is asked about too
        self.assertEqual(len(rec["not_checked"]), 1)
        self.assertNotIn("ai_stopped", rec["coverage"])


class Cost(unittest.TestCase):
    def test_price_per_kind_of_token(self):
        # Sonnet 5.5, per million tokens: $2 in, $2.50 cache write, $0.10 cache read, $10 out
        m = 1_000_000
        self.assertAlmostEqual(judge.cost_usd("claude-sonnet-5-5", m, m, m, m), 14.60)
        self.assertAlmostEqual(judge.cost_usd("claude-sonnet-5-5", 1000, 0, 0, 200), 0.004)

    def test_long_prompts_cost_more_on_haiku_5_5(self):
        self.assertAlmostEqual(judge.cost_usd("claude-haiku-5-5", 100_000, 0, 0, 1000), 0.0105)
        self.assertAlmostEqual(judge.cost_usd("claude-haiku-5-5", 1, 0, 100_000, 1000), 0.0075005)

    def test_dated_model_id(self):
        self.assertEqual(judge.cost_usd("claude-haiku-4-5-20251001", 1000, 0, 0, 0),
                         judge.cost_usd("claude-haiku-4-5", 1000, 0, 0, 0))

    def test_no_price_is_made_up_for_an_unknown_model(self):
        self.assertIsNone(judge.cost_usd("claude-something-9", 1000, 0, 0, 1000))


@unittest.skipIf(anthropic is None, "anthropic not installed")
class CostOfACheck(Folder):
    def test_total_of_a_check(self):
        with api(answer((10_000, 1_000))):      # $0.02 + $0.01 a claim, five claims
            _, cost = self.check()
        self.assertAlmostEqual(cost, 0.15)

    def test_an_answer_that_cannot_be_used_is_still_counted(self):
        with api(answer((10_000, 1_000), stop_reason="max_tokens")):
            rec, cost = self.check()
        self.assertEqual(len(rec["not_checked"]), 4)
        self.assertAlmostEqual(cost, 0.15)


@unittest.skipIf(anthropic is None, "anthropic not installed")
class TwoChecksAtOnce(Folder):
    """A server can run two checks in one process: neither may see the other's report or count its AI use."""

    def test_each_keeps_its_own_report_and_ai_use(self):
        both, kept = threading.Barrier(2, timeout=20), {"Ashby": {}, "Marlowe": {}}

        def one(town, meals):
            at = self.tmp / f"{town}.txt"
            at.write_text("\n\n".join(f"The kitchens of {town} served {n} meals in 2023, as planned." for n in meals))
            run(str(at), [], cache=self.tmp / town, ai="anthropic", workers=3, find_sources=False, kept=kept[town],
                progress=lambda done, total, r=None: done or both.wait())          # both have read their report before the AI is asked
            both.wait()
        with api(answer()), ThreadPoolExecutor(2) as ex:
            for done in [ex.submit(one, "Ashby", (412,)), ex.submit(one, "Marlowe", (380, 381, 382, 383))]:
                done.result(60)
        self.assertEqual({town: k["usage"]["calls"] for town, k in kept.items()}, {"Ashby": 1, "Marlowe": 4})
        self.assertEqual(kept["Marlowe"]["usage"]["output_tokens"], 800)
        for town, k in kept.items():
            self.assertIn(town, k["doc"].pages[0])


@unittest.skipIf(anthropic is None, "anthropic not installed")
class Command(Folder):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(judge.USAGE, {k: 0 for k in judge.USAGE})
        p.start()
        self.addCleanup(p.stop)

    def test_says_what_the_check_cost(self):
        with api(answer((10_000, 1_000))):
            code, said, _ = self.command()
        self.assertEqual(code, 0)
        self.assertIn("AI cost about $0.15", said)

    def test_shows_tokens_when_the_price_is_not_known(self):
        with api(answer((10_000, 1_000))):
            _, said, _ = self.command("--model", "claude-something-9")
        self.assertIn("50,000 tokens in, 5,000 out", said)
        self.assertNotIn("$", said)

    def test_no_cost_is_shown_when_nothing_was_answered(self):
        judge.USAGE.update(calls=2, input_tokens=500)      # an earlier check in the same process
        with api(BAD_KEY):
            _, said, _ = self.command()
        self.assertNotIn("no price known", said)

    def test_stops_with_a_clear_message_at_the_limit(self):
        with api(answer(), OWN_LIMIT):
            code, said, rec = self.command()
        self.assertEqual(code, 3)
        self.assertIn("AI spending limit", said)
        self.assertIn("regain access on 2027-01-01", said)
        self.assertIn("3 claims", said)
        self.assertIn("--pages 1", said)
        self.assertNotIn("Traceback", said)
        self.assertEqual(len(rec["claims"]), 2)     # the finished results are in the file


class ClaudeCli(Folder):
    def claude(self, result, **fields):
        """Put a stand-in `claude` that prints this answer first on the PATH."""
        body = json.dumps({"type": "result", "is_error": False, "result": result, "total_cost_usd": 0, **fields})
        (self.tmp / "answer.json").write_text(body, encoding="utf-8")
        exe = self.tmp / "claude"
        exe.write_text(f"#!/bin/sh\ncat > /dev/null\necho x >> '{self.tmp}/calls'\ncat '{self.tmp}/answer.json'\n")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        return mock.patch.dict(os.environ, PATH=f"{self.tmp}{os.pathsep}{os.environ['PATH']}")

    def calls(self):
        return len((self.tmp / "calls").read_text().split())

    def test_limits_and_sign_in_stop_the_ai_step(self):
        for said in ("You've hit your session limit · resets 3:45pm", "You've hit your org's monthly spend limit",
                     "Credit balance is too low", "Not logged in · Please run /login"):
            with self.subTest(said), self.claude(said, is_error=True):
                (self.tmp / "calls").unlink(missing_ok=True)
                rec, _ = self.check(ai="claude-cli")
                self.assertEqual(self.calls(), 1)
                self.assertIn(said, rec["coverage"]["ai_stopped"])

    def test_another_error_does_not_stop_the_check(self):
        with self.claude("API Error: 500 Internal server error", is_error=True):
            rec, _ = self.check(ai="claude-cli")
        self.assertEqual(self.calls(), 5)
        self.assertNotIn("ai_stopped", rec["coverage"])

    def test_claude_code_not_installed(self):
        with mock.patch.dict(os.environ, PATH=str(self.tmp)):
            rec, _ = self.check(ai="claude-cli")
        self.assertIn("claude", rec["coverage"]["ai_stopped"])

    def test_cost_is_counted(self):
        with self.claude("", structured_output=ANSWER, total_cost_usd=0.03):
            _, cost = self.check(ai="claude-cli")
        self.assertAlmostEqual(cost, 0.15)


@unittest.skipIf(anthropic is None, "anthropic not installed")
class ARuleAndTheAI(unittest.TestCase):
    """With the AI on, a rule's result stands only when the AI step, asked about the same claim, doesn't say the opposite."""
    def asked(self, source, answers):
        claim = Claim("C1", "number", "The kitchens of Ashby served 412 meals in 2023.", 1)
        given = Source("S1", "file", [source], file="kitchens.txt")
        with mock.patch.object(judge, "judge", side_effect=answers) as ai:
            r, cost, note = check.check_claim(claim, Source("D", "document", [claim.text]), [given], ai="anthropic")
        self.assertEqual(ai.call_count, 1)
        return r and (r["result"], r["method"]), cost, note

    def test_a_rule_stands_unless_the_ai_says_the_opposite(self):
        other, same = "The kitchens of Ashby served 380 meals in 2023.", "The kitchens of Ashby served 412 meals in 2023."
        for source, ruled, opposite in ((other, "doesnt_match", "matches"), (same, "matches", "doesnt_match")):
            for said in (ruled, "no_source_found", "your_input", None):
                answer_ = ({"result": said, "method": "judged", "finding": "x"} if said else None, 0.02, "" if said else "undecided: x")
                r, cost, note = self.asked(source, [answer_])
                if source == same and said == ruled:
                    self.assertEqual((r, note), ((ruled, "exact"), ""))
                elif source == same and said:
                    self.assertEqual((r, note[:11]), (None, "undecided: "))                            # a match needs the AI's own
                else:
                    self.assertEqual((r, cost, note), (said and (said, "judged"), answer_[1], answer_[2]), (source, said))
            r, cost, note = self.asked(source, [({"result": opposite, "method": "judged", "finding": "x"}, 0.02, "")])
            self.assertEqual((r, cost), (None, 0.02))
            self.assertRegex(note, r"^undecided: .*[a-z0-9]\. \(kitchens.txt, the page: \u201c.*\u201d\) The AI step reads it differently: x\. Check this one yourself\.$")

    def test_a_rule_stands_when_the_ai_fails(self):
        for e in (judge.JudgeError("529", 0.01), judge.AIStopped("limit", 0.01)):
            self.assertEqual(self.asked("The kitchens of Ashby served 412 meals in 2023.", [e]), (("matches", "exact"), 0.01, ""))


class TheNoteOnAnUndecidedClaim(unittest.TestCase):
    """The reader sees this note, so it never stops in the middle of a sentence or a word."""
    def note(self, finding):
        doc = Source(id="D", kind="document", pages=["Sales were 41 units in May."])
        ans = {"evidence": [], "calculation": "", "finding": finding, "result": "undecided", "no_source_case": ""}
        with api(answer(text=json.dumps(ans))):
            return judge.judge(Claim("C1", "number", "Sales were 41 units in May.", 1), doc, [doc], backend="anthropic")[2]

    def test_a_long_finding_ends_with_a_whole_sentence(self):
        first = "The table on page 7 gives sales for the spring as a whole, and it doesn't say which of them were made in May. "
        self.assertEqual(self.note(first * 2), "undecided: " + (first * 2).strip())
        self.assertEqual(self.note(first * 9), "undecided: " + (first * 3).strip())

    def test_one_endless_sentence_ends_with_a_whole_word(self):
        note = self.note("The table gives sales " + "for the spring and the summer " * 40)
        self.assertTrue(note.endswith(" …"), note[-30:])
        self.assertIn(note[:-2].split()[-1], "for the spring and the summer".split())


@unittest.skipIf(anthropic is None, "anthropic not installed")
class WhenTheCitedSourceCannotBeRead(unittest.TestCase):
    """The reader should learn that the source is what is missing: that is something they can add."""
    def checked(self, result, case, *specs):
        said = "The Ashby survey couldn't be opened, so the 41% can't be checked against it."
        ans = {"evidence": [], "calculation": "", "finding": said, "result": result, "no_source_case": case}
        with tempfile.TemporaryDirectory() as tmp, api(answer(text=json.dumps(ans))):
            (Path(tmp) / "report.txt").write_text("The Ashby survey found that 41% of parents cook less.", encoding="utf-8")
            (Path(tmp) / "other.txt").write_text("Kitchens in Brook Hill opened in spring.", encoding="utf-8")
            rec, _ = run(str(Path(tmp) / "report.txt"), [str(Path(tmp) / s) for s in specs], cache=Path(tmp) / "cache",
                         ai="anthropic", find_sources=False)
        self.assertEqual(rec["claims"], [])
        return rec["not_checked"][0]["reason"], rec["not_checked"][0]["note"]

    def test_the_reason_is_the_source_and_not_that_nothing_was_decided(self):
        said = "The Ashby survey couldn't be opened, so the 41% can't be checked against it."
        for result in ("undecided", "no_source_found"):
            self.assertEqual(self.checked(result, "unread", "other.txt", "survey.txt"),
                             ("source_unavailable", "a source that couldn't be read may hold this: " + said), result)

    def test_nothing_was_looked_for_when_no_source_could_be_read(self):
        for case in ("not_found", "not_in_source"):
            reason, note = self.checked("no_source_found", case, "survey.txt")
            self.assertEqual((reason, note[:25]), ("source_unavailable", "no source could be read: "), case)

    def test_a_table_row_that_only_seemed_odd_is_not_listed_for_it(self):
        row = Claim("T001", "number", "Total | 90", 1, odd=mock.Mock(sure=False, finding="The rows add up to 80.", calculation=""))
        said = {**ANSWER, "result": "undecided", "no_source_case": "unread"}
        with mock.patch.object(check, "with_odd_rows", return_value=[row]), mock.patch.object(judge, "ask_claude_cli", return_value=(said, 0.0)), \
                tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "report.txt").write_text("Total | 90", encoding="utf-8")
            (Path(tmp) / "other.txt").write_text("Kitchens in Brook Hill opened in spring.", encoding="utf-8")
            rec, _ = run(str(Path(tmp) / "report.txt"), [str(Path(tmp) / s) for s in ("other.txt", "survey.txt")], cache=Path(tmp) / "cache",
                         ai="claude-cli", find_sources=False)
        self.assertEqual((rec["claims"], rec["not_checked"]), ([], []))

    def test_it_is_not_taken_from_the_ai_when_every_source_was_read(self):
        reason, note = self.checked("undecided", "unread", "other.txt")
        self.assertEqual((reason, note[:11]), ("undecided", "undecided: "))


def readable(sid, *pages, **kw):
    return Source(id=sid, kind=kw.pop("kind", "web"), pages=list(pages), **kw)


def dead(sid, url="", **kw):
    return Source(id=sid, kind="web" if url else "file", pages=[], url=url, error="HTTPError: HTTP Error 404: Not Found", **kw)


def asked_and_judged(claim, doc, sources, **said):
    """judge() with this made-up AI answer, without a call."""
    ans = {"evidence": [], "calculation": "", "finding": "A finding.", "result": "undecided", "no_source_case": "", **said}
    with mock.patch.object(judge, "ask_claude_cli", return_value=(ans, 0.01)):
        return judge.judge(claim, doc, [doc, *sources])


def ev(source, where, quote):
    return {"source": source, "where": where, "quote": quote}


class TheCitedPageIsShown(unittest.TestCase):
    """A page the claim itself cites is in its question, whatever its score, or the AI can only say it isn't there."""
    TEXT = "About 62% of readers said that the opening hours suit them (https://ashby.example/count)."
    SURVEY = "Readers' survey. Of the readers asked, 48% said that the opening hours suit them. " + "It was held at every branch. " * 25

    def setUp(self):
        self.claim = Claim("C1", "number", self.TEXT, 1, "(https://ashby.example/count)")
        self.doc = Source("D", "document", [self.TEXT])

    def page(self, sid, text, url):
        return readable(sid, text, url=url, found=True)

    def test_a_page_with_no_word_in_common_that_counts(self):
        cited = self.page("S1", self.SURVEY, "https://ashby.example/count")
        with mock.patch.object(judge, "MAX_SHORT_FOUND", 0):        # so that it has to be picked for the claim
            self.assertIn("48% said", "".join(judge.build_prompt(self.claim, self.doc, [self.doc, cited])))

    def test_the_cited_page_goes_before_pages_that_fit_better(self):
        others = [self.page(f"S{i}", f"62% of readers said the opening hours suit them in town {i}. " + "Filler text. " * 1000,
                            f"https://marlowe.example/{i}") for i in range(1, 12)]
        cited = self.page("S12", "48% said yes. " + "Held at every branch. " * 800, "https://ashby.example/count")
        with mock.patch.object(judge, "MAX_SHORT_FOUND", 0):
            prompt = "".join(judge.build_prompt(self.claim, self.doc, [self.doc, *others, cited]))
        self.assertIn("48% said", prompt)
        self.assertEqual(len({i for i in range(1, 12) if f"[S{i} page" in prompt}), judge.MAX_FOUND - 1)

    def test_only_the_sources_shown_are_listed_as_searched(self):
        shown = self.page("S1", self.SURVEY, "https://ashby.example/count")
        hidden = self.page("S2", "Nothing here on that. " * 800, "https://marlowe.example/menu")
        r, *_ = asked_and_judged(self.claim, self.doc, [shown, hidden, dead("S3", "https://carver.example/x", found=True)],
                                 result="no_source_found", no_source_case="not_in_source")
        self.assertEqual(r["searched"], ["D", "https://ashby.example/count"])


class SharedTextStaysTheSame(unittest.TestCase):
    """What is marked as the same for every claim is the same for every claim: the API charges more to keep a text, and
    only reading it again makes up for that."""
    TOWNS = ["Ashby", "Marlowe", "Carver", "Hillford", "Brookton", "Eastham", "Norwell", "Westbury", "Oakdale", "Linfield", "Southam", "Penrith"]

    def prompts(self, size):
        doc = Source("D", "document", ["Kitchens by town."])
        pages = [readable(f"S{i}", f"{t} has {i}0 kitchens. " + "The kitchens open at noon. " * size, found=True,
                          url=f"https://{t.lower()}.example/") for i, t in enumerate(self.TOWNS, 1)]
        claims = [Claim(f"C{i}", "number", f"{t} and {self.TOWNS[i - 1]} have 90 kitchens.", 1) for i, t in enumerate(self.TOWNS)]
        return [judge.build_prompt(c, doc, [doc, *pages]) for c in claims]

    def test_short_found_pages_are_shown_to_every_claim(self):
        asked = self.prompts(20)
        self.assertEqual(len({shared for _, shared, _ in asked}), 1)
        self.assertTrue(all(f"{t} has" in asked[0][1] for t in self.TOWNS))

    def test_those_that_no_longer_fit_are_picked_for_the_claim(self):
        asked = self.prompts(450)
        self.assertEqual(len({shared for _, shared, _ in asked}), 1)
        self.assertLess(len(asked[0][1]), judge.MAX_SHORT_FOUND + 1000)
        for (_, shared, question), town in zip(asked, self.TOWNS):
            self.assertEqual((shared + question).count(f"{town} has"), 1)
        self.assertNotIn("Penrith has", asked[0][1])

    def test_totals_picked_for_one_claim_are_not_kept(self):
        doc = Source("D", "document", ["Kitchens by town."])
        rows = "\n".join(f"kitchens in {t} street {i}: 41" for i in range(60) for t in self.TOWNS)
        s = readable("S1", *["A row of the file. " * 250] * 9, kind="file", totals=rows)
        claims = [Claim("C", "number", f"{t} has 41 kitchens.", 1) for t in self.TOWNS]
        self.assertGreater(len(rows), judge.MAX_TOTALS)
        for c in claims:
            _, shared, question = judge.build_prompt(c, doc, [doc, s])
            self.assertEqual(shared, "")
            self.assertIn("[S1 totals]", question)
        s.totals = rows[:900]
        self.assertEqual(len({judge.build_prompt(c, doc, [doc, s])[1] for c in claims}), 1)
        self.assertIn("[S1 totals]", judge.build_prompt(claims[0], doc, [doc, s])[1])


class TheClaimIsNoEvidenceForItself(unittest.TestCase):
    TEXT = "Enrollment in Ashby cooking classes rose by 12% between 2019 and 2023."
    OWN = "undecided: the AI's only evidence was the claim's own words."

    def judged(self, *evidence, result="matches", text=TEXT, page=TEXT + " More on page 2.",
               other="Cooking classes: 200 cooks in 2019, 224 cooks in 2023.", **said):
        doc = Source("D", "document", [page, other])
        return asked_and_judged(Claim("C1", "number", text, 1), doc, [], result=result, evidence=list(evidence), **said)

    def test_its_own_sentence_is_not_enough(self):
        for quote in (self.TEXT, "enrollment in Ashby cooking classes rose by 12%", self.TEXT + " More on page 2.",
                      "Enrollment in Ashby cooking classes ... 12% between 2019 and 2023."):
            r, cost, note = self.judged(ev("D", "page 1", quote))
            self.assertIsNone(r, quote)
            self.assertEqual((cost, note), (0.01, self.OWN))

    def test_nor_is_it_with_the_number_of_a_note(self):
        marked = self.TEXT.replace("classes", "classes4")
        for quote in (marked, "Ashby cooking classes4 rose by 12%", self.TEXT):
            self.assertEqual(self.judged(ev("D", "page 1", quote), page=marked)[::2], (None, self.OWN), quote)

    def test_a_calculation_without_a_figure_is_none(self):
        for box in (" ", "N/A", "None needed."):
            self.assertEqual(self.judged(ev("D", "page 1", self.TEXT), calculation=box)[::2], (None, self.OWN), box)

    def test_the_same_words_in_a_table_on_another_page_are_evidence(self):
        said = dict(text="In Ashby 41 kitchens are open.", page="In Ashby 41 kitchens are open.", other="Ashby  41 kitchens\nMarlowe  12 kitchens")
        r, _, note = self.judged(ev("D", "page 2", "Ashby 41 kitchens"), **said)
        self.assertEqual((r and r["result"], note), ("matches", ""))
        self.assertEqual(self.judged(ev("D", "page 1", "Ashby 41 kitchens"), **said)[::2], (None, self.OWN))

    def test_a_sentence_that_goes_on_with_its_proof_is_evidence(self):
        text = "Visits doubled between 2019 and 2023."
        r, _, note = self.judged(ev("D", "page 1", text + " They rose from 21,700 to 43,400."), text=text,
                                 page=text + " They rose from 21,700 to 43,400.")
        self.assertEqual((r and r["result"], note), ("matches", ""))

    def test_what_else_the_report_says_is(self):
        other = ev("D", "page 2", "200 cooks in 2019, 224 cooks in 2023")
        r, *_ = self.judged(ev("D", "page 1", self.TEXT), other)
        self.assertEqual((r["result"], r["evidence"]), ("matches", [other]))

    def test_a_claim_right_by_its_own_figures(self):
        r, *_ = self.judged(ev("D", "page 1", self.TEXT), calculation="(224 - 200) / 200 = 12%")
        self.assertEqual(r["result"], "matches")

    def test_the_other_results_may_quote_it(self):
        for result in ("doesnt_match", "your_input"):
            r, *_ = self.judged(ev("D", "page 1", self.TEXT), result=result)
            self.assertEqual(r["result"], result)


class WhichSourceCouldNotBeRead(unittest.TestCase):
    """A dead link is blamed only when it is, or may be, what the claim cites."""
    SURVEY = "https://ashby.example/survey"
    ROW = "Visits | 41,200"

    def judged(self, cited, *sources, text="Visits rose to 41,200 in Ashby.", **said):
        doc = Source("D", "document", [text, self.ROW])
        return asked_and_judged(Claim("C1", "number", text, 1, cited), doc, sources, **said)

    def own_copy(self, cited, *sources):
        return self.judged(cited, *sources, result="matches", evidence=[ev("D", "page 2", self.ROW)])[2]

    def not_found(self, cited, *sources, case="not_found"):
        return self.judged(cited, *sources, result="no_source_found", no_source_case=case, finding="No such work is listed.")

    def test_the_cited_page_was_read_and_another_link_is_dead(self):
        read, other = readable("S1", "On opening hours.", url=self.SURVEY), dead("S2", "https://marlowe.example/menu", found=True)
        self.assertEqual(self.own_copy(f"({self.SURVEY})", read, other),
                         "undecided: only the report itself says this; none of the sources that could be read does.")
        r, *_ = self.not_found(f"({self.SURVEY})", read, other)
        self.assertEqual((r["result"], r["no_source_case"]), ("no_source_found", "not_found"))

    def test_the_cited_page_is_the_dead_one(self):
        other = readable("S2", "On menus.", url="https://marlowe.example/menu")
        self.assertEqual(self.own_copy(f"({self.SURVEY})", dead("S1", self.SURVEY), other),
                         "the cited source couldn't be read: only the report's own copy agrees with this.")
        both = f"({self.SURVEY}); (https://marlowe.example/menu)"
        r, _, note = self.not_found(both, dead("S1", self.SURVEY), other)
        self.assertEqual((r, note), (None, "one of the cited sources couldn't be read: No such work is listed."))

    def test_a_page_nobody_read_is_not_said_to_lack_the_claim(self):
        read = readable("S2", "On menus.", url="https://marlowe.example/menu")
        r, _, note = self.not_found(f"({self.SURVEY})", dead("S1", self.SURVEY), read, case="not_in_source")
        self.assertEqual((r, note), (None, "the cited source couldn't be read: No such work is listed."))
        r, *_ = self.not_found("(Okafor, 2022)", dead("S1", self.SURVEY), read, case="not_in_source")
        self.assertEqual(r["no_source_case"], "not_in_source")          # the AI says that the source is there

    def test_the_ai_blames_a_source_that_was_read(self):
        said = dict(result="undecided", no_source_case="unread", finding="It isn't here.")
        read, other = readable("S1", "On opening hours.", url=self.SURVEY), dead("S2", file="menu.pdf")
        for cited, note in ((f"({self.SURVEY})", "undecided: "), ("(Okafor, 2022)", "a source that couldn't be read may be the cited one: "),
                            ("", "a source that couldn't be read may hold this: ")):
            self.assertEqual(self.judged(cited, read, other, **said)[2], note + "It isn't here.")

    def test_it_may_be_the_cited_one(self):
        r, cost, note = self.not_found("(Okafor, 2022)", readable("S1", "On menus.", title="Menus"), dead("S2", file="survey.pdf"))
        self.assertEqual((r, cost, note), (None, 0.01, "a source that couldn't be read may be the cited one: No such work is listed."))

    def test_nothing_is_called_missing_when_nothing_could_be_read(self):
        r, _, note = self.not_found("", dead("S1", file="survey.pdf"))
        self.assertEqual((r, note), (None, "no source could be read: No such work is listed."))

    def test_the_ai_cannot_blame_a_link_it_was_not_shown(self):
        said = dict(result="undecided", no_source_case="unread", finding="The survey isn't here.")
        hidden = dead("S2", "https://marlowe.example/menu", found=True)
        self.assertEqual(self.judged("(Okafor, 2022)", hidden, **said)[2], "undecided: The survey isn't here.")
        self.assertEqual(self.judged(f"({self.SURVEY})", dead("S1", self.SURVEY, found=True), **said)[2],
                         "the cited source couldn't be read: The survey isn't here.")


class ThePageOfAQuote(unittest.TestCase):
    """The reader is sent to the page that holds the quote, not to the page the AI named."""
    ROW = "Enrollment in Ashby cooking classes rose by 12%"

    def where(self, said, *pages, quote=ROW):
        doc, s = Source("D", "document", ["Classes grew."]), readable("S1", *pages, kind="file")
        r, _, note = asked_and_judged(Claim("C1", "number", "Classes grew by 12%.", 1), doc, [s], result="matches",
                                      evidence=[ev("S1", said, quote)])
        self.assertIsNotNone(r, note)
        return r["evidence"][0]["where"]

    def test_a_wrong_page_is_put_right(self):
        pages = ("Intro.", "Nothing.", "Table 2. " + self.ROW + " in four years.")
        for said, want in (("page 1, Table 2", "page 3, Table 2"), ("Table 2, p. 1", "Table 2, page 3"), ("page 3, Table 2",) * 2,
                           ("S1 page 12", "S1 page 3"), ("pages 1-2", "page 3"), ("pages 2-3", "pages 2-3"), ("page iv", "page 3")):
            self.assertEqual(self.where(said, *pages), want)

    def test_a_missing_page_is_added_when_only_one_can_be_meant(self):
        self.assertEqual(self.where("Table 2", "Intro.", self.ROW), "Table 2, page 2")
        self.assertEqual(self.where("", "Intro.", self.ROW), "page 2")
        self.assertEqual(self.where("Table 2", self.ROW, "Intro.", self.ROW), "Table 2")

    def test_of_several_pages_with_the_quote_the_named_or_the_nearest_is_kept(self):
        pages = (self.ROW, "Intro.", "Intro.", self.ROW)
        self.assertEqual(self.where("page 4", *pages), "page 4")
        self.assertEqual(self.where("page 3, Table 2", *pages), "page 4, Table 2")

    def test_one_page_is_named_and_the_rest_stays_true(self):
        pages = ("Intro.", "Nothing.", self.ROW, "End.")
        for said, want in (("pages 1 and 2", "page 3"), ("pages 1, 2 and 4", "page 3"), ("page 2 and page 4", "page 3"), ("pp. 1-2", "page 3"),
                           ("Page 1 (printed page 47)", "page 3"), ("page 1, Table 2; page 4, Table 5", "page 3"), ("p 1", "page 3"),
                           ("p1, Table 2", "page 3, Table 2"), ("Seite 1", "page 3"), ("page 1 of 3, Table 2", "page 3, Table 2"),
                           ("page 1/3", "page 3"), ("page A-7", "page 3"), ("Table 2 (page 1)", "Table 2 (page 3)"),
                           ("Table P1", "Table P1, page 3"), ("Pillar 2", "Pillar 2, page 3"), ("pages 2, 3 and 4",) * 2,
                           ("page 3 (printed page 47)",) * 2, ("page 1, 2019 column", "page 3, 2019 column")):
            self.assertEqual(self.where(said, *pages), want)

    def test_a_page_set_in_columns_is_kept(self):
        """The lines of the named page run across both columns; the quote stands in one of them."""
        doc = Source("D", "document", ["Classes grew.", "Enrollment in Ashby cooking    The menus are new\nclasses rose by 12%    in every town", self.ROW])
        doc.blocks = [["Classes grew."], ["Enrollment in Ashby cooking\nclasses rose by 12%", "The menus are new\nin every town"], [self.ROW]]
        r, *_ = asked_and_judged(Claim("C1", "number", "Classes grew by 12%.", 1), doc, [], result="matches", evidence=[ev("D", "page 2", self.ROW)])
        self.assertEqual(r["evidence"][0]["where"], "page 2")

    def test_a_web_page_has_no_page_numbers(self):
        self.assertEqual(self.where("second paragraph", self.ROW), "second paragraph")


class TheSameQuestionEachTime(unittest.TestCase):
    def test_passages_get_the_same_score_in_every_run(self):
        """The order of a set differs from run to run, and so did the last digit of a sum made in that order."""
        code = """if True:
            from causiva_check import judge
            from causiva_check.extract import Claim
            from causiva_check.sources import Source
            towns = "ashby marlowe carver hillford brookton eastham norwell westbury oakdale linfield".split()
            s = Source("S1", "file", [" ".join(towns[i:]) or "." for i in range(29)])
            print(repr(judge._scorer(Claim("C1", "number", " ".join(towns), 1), s)(s.pages[0])))"""
        seen = {subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONHASHSEED": str(seed)}, capture_output=True,
                               text=True, check=True, cwd=Path(__file__).parents[1]).stdout for seed in range(1, 5)}
        self.assertEqual(len(seen), 1, seen)


class AnswersThatCannotBeUsed(Folder):
    """One answer that isn't what was asked for costs one claim, never the whole check."""
    def run_with(self, *answers):
        outs = iter(answers)
        last = answers[-1]
        with mock.patch.object(judge.subprocess, "run", side_effect=lambda *a, **k: mock.Mock(stdout=json.dumps(next(outs, last)), stderr="")):
            return self.check(ai="claude-cli")

    def test_the_other_claims_are_kept(self):
        good = {"structured_output": ANSWER, "total_cost_usd": 0.01}
        for said, why in (("Here it is: {evidence: none, result: undecided}", "the answer was not valid JSON"),
                          ('{"answer": "I cannot decide this"}', "the answer gives no result"),
                          ('{"result": "perhaps"}', "the answer gives no result")):
            rec, cost = self.run_with(good, {"result": said, "total_cost_usd": 0.02}, good)
            self.assertEqual([c["note"] for c in rec["not_checked"]], ["AI step failed: " + why])
            self.assertEqual(len([c for c in rec["claims"] if c["result"] == "your_input"]), 3)
            self.assertAlmostEqual(cost, 0.06)

    def test_an_answer_with_the_wrong_kinds_of_values(self):
        rec, _ = self.run_with({"result": json.dumps({"result": "matches", "evidence": "none", "finding": None}), "total_cost_usd": 0})
        self.assertEqual({c["note"] for c in rec["not_checked"]}, {"no evidence given"})


class EvidenceThatIsNotNeeded(unittest.TestCase):
    """"No source found" needs no evidence, so an empty box doesn't undo it."""
    def judged(self, *evidence, result="no_source_found"):
        doc = Source("D", "document", ["Ashby has 41 kitchens."])
        sources = [readable("S1", "Marlowe has 12 kitchens."), dead("S2", file="survey.pdf")]
        return asked_and_judged(Claim("C1", "number", "Ashby has 41 kitchens.", 1), doc, sources, result=result,
                                no_source_case="not_in_source", evidence=list(evidence))

    def test_an_empty_quote_or_an_unreadable_source_is_left_out(self):
        for e in (ev("S1", "", ""), ev("S1", "", " … "), ev("S2", "page 1", "couldn't be read")):
            r, _, note = self.judged(e)
            self.assertIsNotNone(r, note)
            self.assertEqual((r["result"], r["evidence"]), ("no_source_found", []))

    def test_an_invented_quote_still_undoes_it(self):
        r, _, note = self.judged(ev("S1", "", "Ashby is not mentioned"))
        self.assertIsNone(r)
        self.assertIn("evidence quote not found in S1", note)

    def test_a_quote_that_starts_inside_a_broken_word_gets_the_whole_word_back(self):
        doc = Source("D", "document", ["Ashby has 41 kitchens."])
        text = "The survey of 2031 counted the meals of non-\n   members in 12 kitchens of Ashby.\nIt left out the well-\nknown ones."
        for given, shown in (("members in 12 kitchens of Ashby.", "non-members in 12 kitchens of Ashby."), ("known ones", "well-known ones"),
                             ("counted the meals of non-", "counted the meals of non-")):
            r, _, note = asked_and_judged(Claim("C1", "number", "Ashby has 41 kitchens.", 1), doc, [readable("S1", text)], result="doesnt_match", evidence=[ev("S1", "page 1", given)])
            self.assertIsNotNone(r, note)
            self.assertEqual([e["quote"] for e in r["evidence"]], [shown])
        for wrong in ("members in 13 kitchens", "embers in 12 kitchens", "the members in 12 kitchens", "ones known"):
            r, _, note = asked_and_judged(Claim("C1", "number", "Ashby has 41 kitchens.", 1), doc, [readable("S1", text)], result="doesnt_match", evidence=[ev("S1", "page 1", wrong)])
            self.assertIsNone(r, wrong)
            self.assertIn("evidence quote not found in S1", note)

    def test_the_other_results_still_need_evidence(self):
        self.assertEqual(self.judged(ev("S1", "", ""), result="doesnt_match")[::2], (None, "no evidence given"))
        self.assertEqual(self.judged(ev("S2", "page 1", "41 kitchens"), result="doesnt_match")[2],
                         "the AI's evidence names S2, which couldn't be read, so its answer was dropped.")
        self.assertEqual(self.judged(ev("S7", "page 1", "41 kitchens"), result="doesnt_match")[2], "evidence names an unknown source 'S7'")


class ClaudeCodeSideBySide(Folder):
    def test_claims_are_asked_side_by_side_from_the_first(self):
        """Only the API keeps a text between claims, so only there the first claim goes ahead of the others."""
        together = threading.Barrier(5, timeout=5)

        def slow(*a, **k):
            together.wait()         # goes on only when all five claims are being asked at once
            return ANSWER, 0.0
        with mock.patch.object(judge, "ask_claude_cli", slow):
            rec, _ = self.check(ai="claude-cli", workers=5)
        self.assertEqual(len([c for c in rec["claims"] if c["result"] == "your_input"]), 4)


if __name__ == "__main__":
    unittest.main()
