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
        self.assertEqual(ui.asset("studio.js").count(b"await UI.restoreMacProtection("), 2)
        self.assertIn(b"UI.startMacStudio =", ui.asset("mac.js"))
        self.assertNotIn("mac.js", workspace_page(desktop=True))
        self.assertNotIn("mac.css", workspace_page(desktop=True))

    def test_shared_queue_and_image_controls(self):
        html = ui.page()
        for control in ("media-file", "image-queue", "queue-list", "queue-new", "queue-refresh",
                        "cancel-run", "history-list", "download", "comparison", "split",
                        "creativity", "creativity-base", "creativity-protect", "protect", "feather",
                        "mask-canvas", "mask-tools", "mask-brush", "mask-eraser", "edit-mask",
                        "chroma-denoise", "upscale-deblur", "upscale-deblur-mode", "notes", "models-slot",
                        "mac-deblur-download", "mac-deblur-terms"):
            self.assertEqual(html.count(f'id="{control}"'), 1)
        self.assertEqual(re.findall(r'name="factor" value="(\d)"', html), ["1", "2", "4"])
        self.assertEqual(re.findall(r'data-creativity="(\d)"', html), ["2", "4", "6"])
        self.assertIn('data-status="/models" data-start="/models/download"', html)
        for name in ("queue.js", "models-button.js", "models-button.css"):
            self.assertEqual(ui.asset(name), (ui.ROOT / "web" / name).read_bytes())
        self.assertNotIn(b"#models-slot", ui.asset("mac.css"))
        self.assertNotIn(b"#mask-tools", ui.asset("mac.css"))
        self.assertNotIn(b"mac-omitted", ui.asset("mac.js"))

    def test_asset_allowlist(self):
        for name in ("../mac.js", "../server.py", "/etc/passwd", "video.js", "models.json",
                     "analytics.js", "mac/ui.py", "workspace.html", "mac.js/../studio.js"):
            with self.subTest(name=name), self.assertRaises(FileNotFoundError):
                ui.asset(name)


if __name__ == "__main__":
    unittest.main()
