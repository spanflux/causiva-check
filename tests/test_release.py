"""What a release needs: one version number everywhere, and a listing the MCP registry will accept."""
import json
import re
import unittest
from pathlib import Path

from causiva_check import __version__

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
LISTING = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))


class Release(unittest.TestCase):
    def test_one_version_everywhere(self):
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'\nversion = "{__version__}"\n', project)
        self.assertIn(f"**Version {__version__}**", README)
        self.assertRegex((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"),
                         rf"\A# Changelog\n\n## {re.escape(__version__)}, ")
        self.assertEqual(LISTING["version"], __version__)
        self.assertEqual([p["version"] for p in LISTING["packages"]], [__version__])

    def test_registry_can_match_the_package(self):
        # The registry reads the package's page on PyPI (this README) and looks for the listing's name in it.
        self.assertRegex(README, rf"mcp-name: {re.escape(LISTING['name'])}\s")
        self.assertLessEqual(len(LISTING["description"]), 100)


if __name__ == "__main__":
    unittest.main()
