"""The AI step: what happens when the AI account stops answering, and what a check costs.

The Anthropic tests use the real `anthropic` package against a small server on this computer, so nothing leaves it
and nothing is billed. They need the [ai] extra. The claude-cli tests put a stand-in `claude` first on the PATH."""
import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from causiva_check import cli, judge
from causiva_check.check import run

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
        self.assertEqual(len(calls), 4)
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
        with api(answer((10_000, 1_000))):      # $0.02 + $0.01 a claim, four claims for the AI
            _, cost = self.check()
        self.assertAlmostEqual(cost, 0.12)

    def test_an_answer_that_cannot_be_used_is_still_counted(self):
        with api(answer((10_000, 1_000), stop_reason="max_tokens")):
            rec, cost = self.check()
        self.assertEqual(len(rec["not_checked"]), 4)
        self.assertAlmostEqual(cost, 0.12)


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
        self.assertIn("AI cost about $0.12", said)

    def test_shows_tokens_when_the_price_is_not_known(self):
        with api(answer((10_000, 1_000))):
            _, said, _ = self.command("--model", "claude-something-9")
        self.assertIn("40,000 tokens in, 4,000 out", said)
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
        self.assertEqual(self.calls(), 4)
        self.assertNotIn("ai_stopped", rec["coverage"])

    def test_claude_code_not_installed(self):
        with mock.patch.dict(os.environ, PATH=str(self.tmp)):
            rec, _ = self.check(ai="claude-cli")
        self.assertIn("claude", rec["coverage"]["ai_stopped"])

    def test_cost_is_counted(self):
        with self.claude("", structured_output=ANSWER, total_cost_usd=0.03):
            _, cost = self.check(ai="claude-cli")
        self.assertAlmostEqual(cost, 0.12)


if __name__ == "__main__":
    unittest.main()
