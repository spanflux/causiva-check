"""End-to-end test of the MCP server over stdio, as an agent would use it. Needs the [mcp] extra."""
import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
except ImportError:  # pragma: no cover
    ClientSession = None

FIX = Path(__file__).parent / "fixtures"


def _data(res):
    if getattr(res, "structuredContent", None):
        d = res.structuredContent
        return d.get("result", d) if set(d) == {"result"} else d
    return json.loads(res.content[0].text)


async def _session_run(fn, args=("-m", "causiva_check.mcp_server")):
    params = StdioServerParameters(command=sys.executable, args=list(args),
                                   env={"CAUSIVA_CACHE": str(FIX.parent / ".cache-test")})
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


@unittest.skipIf(ClientSession is None, "mcp not installed")
class MCP(unittest.TestCase):
    def call(self, name, **args):
        return asyncio.run(_session_run(lambda s: s.call_tool(name, args)))

    def test_tools_listed(self):
        tools = asyncio.run(_session_run(lambda s: s.list_tools()))
        names = {t.name for t in tools.tools}
        self.assertEqual(names, {"check_document", "check_claim", "verify_quote", "find_passages"})

    def test_the_main_command_starts_it_too(self):
        # MCP clients that install from the registry run the package's own command: causiva-check mcp
        tools = asyncio.run(_session_run(lambda s: s.list_tools(), ("-m", "causiva_check.cli", "mcp")))
        self.assertEqual(len(tools.tools), 4)

    def test_claim_wrong_row(self):
        d = _data(self.call("check_claim", claim="The school lunch rate in Ada County is 21.4 per 1,000 pupils",
                            sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["result"], "not_checked")                # which row a claim means is for a reader
        self.assertIn("The source's row for Ada", d["note"])
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "lunches.txt"
            f.write_text("The school lunch rate in Ada County is 12.6 per 1,000 pupils.\n", encoding="utf-8")
            d = _data(self.call("check_claim", claim="The school lunch rate in Ada County is 21.4 per 1,000 pupils", sources=[str(f)]))
        self.assertEqual(d["result"], "not_checked")                # nor is a wrong figure for a rule alone
        self.assertIn("The source gives 12.6", d["note"])

    def test_claim_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "lunches.txt"
            f.write_text("Ada has 18 schools. The school lunch rate in Ada County is 12.6 per 1,000 pupils.\n", encoding="utf-8")
            d = _data(self.call("check_claim", claim="The school lunch rate in Ada County is 12.6 per 1,000 pupils", sources=[str(f)]))
        self.assertEqual(d["result"], "matches")

    def test_name_at_sentence_start(self):
        d = _data(self.call("check_claim", claim="Bellmont County's school lunch rate is 17.9 per 1,000 pupils",
                            sources=[str(FIX / "rates.txt")]))
        self.assertIn("The source's row for Bellmont", d["note"])

    def test_verify_quote(self):
        d = _data(self.call("verify_quote", quote="publishes these rates every year in March", source=str(FIX / "rates.txt")))
        self.assertTrue(d["found"])
        d = _data(self.call("verify_quote", quote="publishes these rates every month", source=str(FIX / "rates.txt")))
        self.assertFalse(d["found"])

    def test_verify_quote_gives_the_sources_own_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "kitchens.txt"
            source.write_text("The kitchens12 of Ashby served\n412,030 meals.\n\nTown   Cooks   Meals\nMarlowe   30   9,310\n")
            for quote, exact, text in (("The kitchens of Ashby served 412,030 meals", False, "The kitchens12 of Ashby served 412,030 meals"),
                                       ("of Ashby served 412,030 meals.", True, "of Ashby served 412,030 meals"),
                                       ("Marlowe 9,310", False, "Marlowe 30 9,310")):
                d = _data(self.call("verify_quote", quote=quote, source=str(source)))
                self.assertEqual(d, {"found": True, "page": 1, "exact": exact, "text": text})
            d = _data(self.call("verify_quote", quote="of Ashby served 412 meals", source=str(source)))
            self.assertFalse(d["found"])

    def test_verify_quote_says_exact_only_when_nothing_else_differs(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "kitchens.txt"
            source.write_text("Meals: -12% in Ashby.\nThe council quickly closed 30 kitchens.\nIt served <412 meals.\nCooks ... 9\n")
            for quote, exact, text in (("-12% in Ashby", True, "-12% in Ashby"), ("served 412 meals", False, "served <412 meals"),
                                       ("The council ... closed 30 kitchens", False, "The council ... closed 30 kitchens"),
                                       ("Cooks ... 9", True, "Cooks ... 9"), ("the COUNCIL | quickly", True, "The council quickly")):
                d = _data(self.call("verify_quote", quote=quote, source=str(source)))
                self.assertEqual(d, {"found": True, "page": 1, "exact": exact, "text": text})

    def test_document(self):
        d = _data(self.call("check_document", document=str(FIX / "report.txt"), sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["causiva"], "0.1")
        self.assertEqual([(c["result"], c["calculation"][-6:]) for c in d["claims"]], [("doesnt_match", "+50.0%")])        # not 60%
        self.assertIn("coverage", d)

    def test_passages(self):
        d = _data(self.call("find_passages", claim="Bellmont's rate is 21.4", sources=[str(FIX / "rates.txt")]))
        self.assertIn("Bellmont", d["passages"])


if __name__ == "__main__":
    unittest.main()
