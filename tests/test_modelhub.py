import hashlib
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from modelhub import HEADROOM, ModelHub


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = self.root / "app" / "weights"
        self.target.parent.mkdir()
        self.partial = self.target.with_suffix(".download")
        entry = {"path": "weights", "url": "https://example.invalid/weights", "size": 6,
                 "sha256": hashlib.sha256(b"abcdef").hexdigest()}
        self.hub = ModelHub(self.root / "engine", [entry], target=lambda _: self.target)
        self.open = self.enterContext(patch("modelhub.urllib.request.urlopen"))
        self.usage = self.enterContext(patch("modelhub.shutil.disk_usage",
                                             return_value=SimpleNamespace(free=HEADROOM + 6)))

    def download(self, data, status=200):
        response = io.BytesIO(data)
        response.status = status
        self.open.return_value = response
        self.hub.start()
        self.hub.thread.join(3)
        self.assertFalse(self.hub.thread.is_alive())
        return self.hub.status()

    def test_resume_only_requires_remaining_space_and_counts_progress_once(self):
        self.partial.write_bytes(b"abcd")
        self.usage.return_value.free = HEADROOM + 2
        self.assertEqual(self.hub.status()["missing_bytes"], 2)
        status = self.download(b"ef", 206)
        self.assertEqual(self.open.call_args.args[0].get_header("Range"), "bytes=4-")
        self.usage.assert_called_once_with(self.target.parent)
        self.assertEqual((status["state"], status["done"], status["total"]), ("done", 6, 6))
        self.assertEqual(status["missing"], 0)
        self.assertEqual(self.target.read_bytes(), b"abcdef")
        self.assertFalse(self.partial.exists())

    def test_ignored_range_replaces_partial_and_bad_digest_never_replaces_target(self):
        self.target.write_bytes(b"old")
        self.partial.write_bytes(b"abc")
        status = self.download(b"123456")
        self.assertEqual(status["state"], "error")
        self.assertIn("SHA-256", status["message"])
        self.assertFalse(self.partial.exists())
        self.assertEqual(self.target.read_bytes(), b"old")
        self.assertEqual(self.download(b"abcdef")["state"], "done")

    def test_oversized_download_stops_before_writing_extra_bytes(self):
        self.partial.write_bytes(b"abc")
        status = self.download(b"defg", 206)
        self.assertEqual(status["state"], "error")
        self.assertEqual(self.partial.read_bytes(), b"abc")
        self.assertFalse(self.target.exists())

    def test_inaccessible_optional_model_does_not_break_status(self):
        with patch.object(Path, "stat", side_effect=PermissionError):
            status = self.hub.status()
        self.assertEqual((status["missing"], status["missing_bytes"]), (1, 6))

    def test_unavailable_volume_reports_error_before_downloading(self):
        self.usage.side_effect = OSError("drive unavailable")
        self.hub.start()
        status = self.hub.status()
        self.assertEqual(status["state"], "error")
        self.assertIn("disk space", status["message"])
        self.open.assert_not_called()
        self.assertIsNone(self.hub.thread)

    def test_oversized_partial_is_replaced_without_reserving_space_twice(self):
        self.partial.write_bytes(b"abcdefg")
        self.usage.return_value.free = HEADROOM + 1
        self.assertEqual(self.hub.status()["missing_bytes"], 6)
        self.assertEqual(self.download(b"abcdef")["state"], "done")
        self.assertFalse(self.open.call_args.args[0].has_header("Range"))
        self.assertEqual(self.target.read_bytes(), b"abcdef")

    def test_space_consumed_during_download_leaves_resumable_file(self):
        self.usage.side_effect = [SimpleNamespace(free=HEADROOM + 6), SimpleNamespace(free=HEADROOM)]
        with patch("modelhub.CHUNK", 3), patch("modelhub.SPACE_CHECK_BYTES", 3):
            status = self.download(b"abcdef")
        self.assertEqual(status["state"], "error")
        self.assertIn("disk space", status["message"])
        self.assertEqual(self.partial.read_bytes(), b"abc")
        self.assertFalse(self.target.exists())
