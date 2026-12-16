"""Smoke-test the Mac workspace against the shared web files during packaging."""
import re
import unittest

from mac import ui
from workspace import workspace_page


class WorkspaceTests(unittest.TestCase):
    def test_assets_and_startup(self):
        html = ui.page()
        files = re.findall(r'(?:src|href)="/assets/([^"?]+)', html)
        self.assertEqual(set(files), ui.SHARED | ui.MAC)
        self.assertLess(files.index("queue.js"), files.index("mac.js"))
        self.assertLess(files.index("mac.js"), files.index("studio.js"))
        for name in files:
            self.assertTrue(ui.asset(name))
        self.assertIn(b"UI.startMacStudio();", ui.asset("studio.js"))
        self.assertIn(b"UI.startMacStudio =", ui.asset("mac.js"))
        self.assertNotIn("mac.js", workspace_page(desktop=True))
        self.assertNotIn("mac.css", workspace_page(desktop=True))

    def test_shared_queue_and_image_controls(self):
        html = ui.page()
        for control in ("media-file", "image-queue", "queue-list", "queue-new", "queue-refresh",
                        "cancel-run", "history-list", "download", "comparison", "split"):
            self.assertEqual(html.count(f'id="{control}"'), 1)
        self.assertEqual(re.findall(r'name="factor" value="(\d)"', html), ["1", "2", "4"])
        self.assertEqual(ui.asset("queue.js"), (ui.ROOT / "web" / "queue.js").read_bytes())

    def test_asset_allowlist(self):
        for name in ("../mac.js", "../server.py", "/etc/passwd", "video.js", "models-button.js",
                     "analytics.js", "mac/ui.py", "workspace.html", "mac.js/../studio.js"):
            with self.subTest(name=name), self.assertRaises(FileNotFoundError):
                ui.asset(name)


if __name__ == "__main__":
    unittest.main()
