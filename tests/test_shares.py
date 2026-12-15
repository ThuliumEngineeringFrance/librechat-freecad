import os
from pathlib import Path
import tempfile
import unittest

from worker.shares import FORMATS, prune, publish


class ShareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.store = root / "private"
        self.model = self.store / ("model-" + "a" * 32)
        self.model.mkdir(parents=True)
        self.public = root / "public"
        self.public.mkdir()
        for fmt, name in FORMATS.items():
            (self.model / name).write_text(fmt, encoding="utf-8")
        (self.model / "private.json").touch()

    def test_expire_and_republish_without_regeneration(self):
        first = publish(self.store, self.public, 10, self.model.name, clock=lambda: 1000)
        self.assertEqual(first["status"], "shared")
        old = next(self.public.iterdir())
        self.assertRegex(old.name, r"^[a-f0-9]{48}$")
        self.assertEqual({path.name for path in old.iterdir()}, set(FORMATS.values()))
        for fmt, name in FORMATS.items():
            self.assertEqual(first["downloads"][fmt]["url"], f"librechat-freecad-shares/{old.name}/{name}")
            self.assertEqual((old / name).read_text(encoding="utf-8"), fmt)
        prune(self.public, now=1599)
        self.assertTrue(old.exists())
        prune(self.public, now=1600)
        self.assertFalse(old.exists())
        self.assertTrue(self.model.is_dir())
        second = publish(self.store, self.public, 10, self.model.name, clock=lambda: 1700)
        self.assertNotEqual(first["downloads"], second["downloads"])
        self.assertEqual(second["status"], "shared")
        self.assertFalse(old.exists())

    def test_reject_invalid_missing_disabled_and_incomplete_models(self):
        for invalid in ("../../outside", self.model.name + "/", None):
            self.assertEqual(publish(self.store, self.public, 10, invalid)["status"], "invalid")
        self.assertEqual(publish(self.store, None, 10, self.model.name)["status"], "unavailable")
        (self.model / "model.stl").unlink()
        self.assertEqual(publish(self.store, self.public, 10, self.model.name)["status"], "unavailable")
        self.assertEqual(list(self.public.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "Nécessite des liens symboliques POSIX")
    def test_never_publish_symlinks_or_follow_them_in_cleanup(self):
        alias = self.store / ("model-" + "b" * 32)
        alias.symlink_to(self.model, target_is_directory=True)
        self.assertEqual(publish(self.store, self.public, 10, alias.name)["status"], "unavailable")
        public_alias = self.public / ("c" * 48)
        public_alias.symlink_to(self.model, target_is_directory=True)
        unrelated = self.public / "unrelated"
        unrelated.mkdir()
        prune(self.public, now=10**12)
        self.assertTrue(unrelated.exists())
        self.assertTrue(public_alias.is_symlink())
        self.assertTrue(self.model.exists())
