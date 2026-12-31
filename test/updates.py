"""Update rules and file checks. Run with the installed Python, like test/photos.py."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import updates


def release(tag, body="", **changes):
    asset = {"name": updates.SETUP, "size": 5, "digest": "sha256:" + hashlib.sha256(b"setup").hexdigest(),
             "browser_download_url": updates.DOWNLOADS + tag + "/" + updates.SETUP, **changes.pop("asset", {})}
    return {"tag_name": tag, "body": body, "assets": [asset], **changes}


class Rules(unittest.TestCase):
    def test_versions(self):
        self.assertIsNone(updates.newest([release("v2.0.1"), release("v2.1.0")], "2.1.0"))
        self.assertEqual(updates.newest([release("v2.9.0"), release("v2.10.0")], "2.1.0")["version"], "2.10.0")
        hidden = [release("v3.0.0", draft=True), release("v3.0.0", prerelease=True), release("test")]
        self.assertIsNone(updates.newest(hidden, "2.1.0"))

    def test_levels_cover_skipped_versions(self):
        feed = [release("v2.3.0"), release("v2.2.0", "- Fix\n<!-- update: required -->"), release("v2.1.0")]
        self.assertEqual(updates.newest(feed, "2.1.0")["level"], "required")
        self.assertEqual(updates.newest(feed, "2.2.0")["level"], "optional")

    def test_only_checked_files_from_the_repository(self):
        for asset in ({"digest": None}, {"browser_download_url": "https://example.com/setup.exe"}, {"name": "other.exe"},
                      {"size": 0}):
            self.assertIsNone(updates.newest([release("v9.0.0", asset=asset)], "2.1.0"))

    def test_notes_are_plain_text(self):
        body = "Intro\n- **Faster** `x` [guide](https://a.b)\r\n* Second\n<!-- update: required -->"
        self.assertEqual(updates.notes(body), ["Faster x guide", "Second"])

    def test_damaged_installer_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            updates.FOLDER = Path(folder)
            app = updates.Updates()
            app.available = updates.newest([release("v9.0.0")], "2.1.0")
            path = updates.FOLDER / app.available["entry"]["path"]
            path.write_bytes(b"setup")
            self.assertEqual(app.verified(), "9.0.0")
            path.write_bytes(b"wrong")
            self.assertIsNone(app.verified())
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
