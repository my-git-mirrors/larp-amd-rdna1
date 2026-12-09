"""Exercise release discovery and replacement with disposable local assets."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import updater


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.content = b"new appimage contents"
        self.app = self.root / "download"
        self.app.write_bytes(self.content)
        self.checksum = self.root / "checksum"
        self.checksum.write_text(hashlib.sha256(self.content).hexdigest() + "  " + updater.ASSET + "\n")
        self.release = {"url": self.app.as_uri(), "checksum_url": self.checksum.as_uri()}

    def test_discovery_and_install_through_symlink(self):
        assets = [{"name": updater.ASSET, "browser_download_url": self.release["url"]},
                  {"name": updater.ASSET + ".sha256", "browser_download_url": self.release["checksum_url"]}]
        listing = self.root / "releases.json"
        listing.write_text(json.dumps([{"tag_name": "1.5.3", "assets": []},
                                       {"tag_name": "2.0.0", "prerelease": True, "assets": assets},
                                       {"tag_name": "1.5.1", "assets": assets},
                                       {"tag_name": "1.5.2", "assets": assets}]))
        with patch.object(updater, "API", listing.as_uri()):
            release = updater.latest()
        self.assertEqual(release["version"], "1.5.2")
        target = self.root / "real.AppImage"
        target.write_bytes(b"old")
        target.chmod(0o751)
        link = self.root / "link.AppImage"
        link.symlink_to(target.name)
        updater.install(release, link)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), self.content)
        self.assertEqual(target.stat().st_mode & 0o777, 0o751)
        self.assertEqual(next(self.root.glob("real.AppImage.previous-*")).read_bytes(), b"old")

    def test_bad_checksum_leaves_original_and_no_backup(self):
        target = self.root / "app"
        target.write_bytes(b"old")
        self.checksum.write_text("0" * 64)
        with self.assertRaisesRegex(ValueError, "checksum"):
            updater.install(self.release, target)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob("*.previous-*")))
        self.assertFalse(list(self.root.glob(".larp-xmem-update-*")))

    def test_versions_do_not_downgrade_or_guess_for_shas(self):
        self.assertTrue(updater.is_newer("1.5.1", "1.5.2"))
        self.assertFalse(updater.is_newer("1.5.3", "1.5.2"))
        self.assertFalse(updater.is_newer("1.5", "1.5.0"))
        self.assertFalse(updater.is_newer("a9dfd49f", "1.5.2"))

    def test_failed_replace_keeps_original_and_cleans_temporary_files(self):
        target = self.root / "app"
        target.write_bytes(b"old")
        with patch.object(updater.os, "replace", side_effect=OSError("read only")):
            with self.assertRaisesRegex(OSError, "read only"):
                updater.install(self.release, target)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob("app.previous-*")))
        self.assertFalse(list(self.root.glob(".larp-xmem-update-*")))

    def test_empty_checksum_and_missing_download_preserve_original(self):
        target = self.root / "app"
        target.write_bytes(b"old")
        self.checksum.write_text("")
        with self.assertRaisesRegex(ValueError, "Invalid update checksum"):
            updater.install(self.release, target)
        self.checksum.write_text(hashlib.sha256(self.content).hexdigest())
        self.app.unlink()
        with self.assertRaises(OSError):
            updater.install(self.release, target)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse(list(self.root.glob(".larp-xmem-update-*")))


if __name__ == "__main__":
    unittest.main()
