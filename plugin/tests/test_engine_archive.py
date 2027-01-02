"""V3.0.1: the engine archive lite/README.md links to is reproducible and pinned by SHA-256."""

import hashlib
import importlib.util
import os
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(TOOLS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EngineArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tar = _load("engine_tarball")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.a = os.path.join(cls.tmp.name, "a.tar.gz")
        cls.sha = cls.tar.build("9.9", cls.a)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_tree_same_checksum(self):
        b = os.path.join(self.tmp.name, "b.tar.gz")
        self.assertEqual(self.tar.build("9.9", b), self.sha)
        self.assertEqual(hashlib.sha256(open(self.a, "rb").read()).hexdigest(), self.sha)

    def test_holds_the_engine_under_one_folder(self):
        with tarfile.open(self.a) as t:
            names = t.getnames()
            kipcb = t.getmember("viaduct-9.9/plugin/bin/kipcb")
        self.assertIn("viaduct-9.9/LICENSE", names)
        self.assertTrue(all(n.startswith("viaduct-9.9/") for n in names))
        self.assertTrue(kipcb.mode & 0o100)
        self.assertFalse(any("__pycache__" in n or n.startswith("viaduct-9.9/lite/") for n in names))


class LitePinsChecksumTests(unittest.TestCase):
    def test_install_steps_verify_before_unpacking(self):
        lite = _load("build_lite")
        with tempfile.TemporaryDirectory() as tmp:
            out = lite.build(os.path.join(tmp, "lite"), version="9.9")
            text = open(os.path.join(out, "README.md"), encoding="utf-8").read()
        self.assertIn('= "%s" ] &&' % ("0" * 64), text)
        self.assertLess(text.index("0" * 64), text.index("tar -xzf"))     # checked before unpacking
        self.assertIn("releases/download/v9.9/viaduct-engine-v9.9.tar.gz", text)

    def test_release_build_needs_a_matching_checksum(self):
        lite = _load("build_lite")
        self.assertEqual(lite.engine_sha("0.0.0-none", required=False), "0" * 64)
        with self.assertRaises(SystemExit):
            lite.engine_sha("0.0.0-none", required=True)


if __name__ == "__main__":
    unittest.main()
