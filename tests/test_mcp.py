"""End-to-end test of the MCP server over stdio, as an agent would use it. Needs the [mcp] extra."""
import asyncio
import json
import sys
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
        d = _data(self.call("check_claim", claim="The teen birth rate in Ada County is 21.4 per 1,000 girls",
                            sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["result"], "doesnt_match")
        self.assertEqual(d["method"], "exact")

    def test_claim_matches(self):
        d = _data(self.call("check_claim", claim="The teen birth rate in Ada County is 12.6 per 1,000 girls",
                            sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["result"], "matches")

    def test_name_at_sentence_start(self):
        d = _data(self.call("check_claim", claim="Bellmont County's teen birth rate is 17.9 per 1,000 girls",
                            sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["result"], "doesnt_match")

    def test_verify_quote(self):
        d = _data(self.call("verify_quote", quote="publishes these rates every year in March", source=str(FIX / "rates.txt")))
        self.assertTrue(d["found"])
        d = _data(self.call("verify_quote", quote="publishes these rates every month", source=str(FIX / "rates.txt")))
        self.assertFalse(d["found"])

    def test_document(self):
        d = _data(self.call("check_document", document=str(FIX / "report.txt"), sources=[str(FIX / "rates.txt")]))
        self.assertEqual(d["causiva"], "0.1")
        results = sorted(c["result"] for c in d["claims"])
        self.assertIn("doesnt_match", results)          # 60% vs 50%, and Ada's 21.4
        self.assertIn("coverage", d)

    def test_passages(self):
        d = _data(self.call("find_passages", claim="Bellmont's rate is 21.4", sources=[str(FIX / "rates.txt")]))
        self.assertIn("Bellmont", d["passages"])


if __name__ == "__main__":
    unittest.main()
