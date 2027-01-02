"""V3.4.1: the directory edition's listing (its README and plugin.json)."""
import json
import os
import re
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "tools"))
import build_lite  # noqa: E402


class DirectoryListing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = build_lite.build(os.path.join(tmp.name, "lite"), version="9.9")
        self.readme = open(os.path.join(self.out, "README.md"), encoding="utf-8").read()

    def test_says_what_it_is(self):
        m = json.load(open(os.path.join(self.out, ".claude-plugin", "plugin.json")))
        self.assertEqual(m["name"], "viaduct")      # the install name must never change
        self.assertIn("PCB Design", m["displayName"])
        self.assertIn("you install", m["description"])

    def test_readme_covers_the_directory_policy(self):
        self.assertGreaterEqual(len(re.findall(r"^- `/viaduct:", self.readme, re.M)), 3)
        for needed in ("privacy.html", "/issues", "SHA-256", "JLCPCB", "~/.viaduct/kipcb"):
            self.assertIn(needed, self.readme)
        self.assertNotIn("{v}", self.readme)

    def test_links_out_of_the_folder_are_refused(self):
        with open(os.path.join(self.out, "README.md"), "a", encoding="utf-8") as f:
            f.write("[x](../README.md)")
        self.assertTrue(any("outside" in p for p in build_lite.check(self.out)))

    def test_anything_that_installs_is_refused(self):
        self.assertEqual(build_lite.check(self.out), [])
        with open(os.path.join(self.out, "skills", "fab", "SKILL.md"), "a", encoding="utf-8") as f:
            f.write("Run `pip install something`.")
        self.assertTrue(any("install something" in p for p in build_lite.check(self.out)))


if __name__ == "__main__":
    unittest.main()
