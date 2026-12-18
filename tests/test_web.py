"""Optional browser regressions. Requires Playwright plus Edge on Windows or Chromium elsewhere."""

import base64
import sys
import unittest
from urllib.parse import urlsplit

from workspace import WEB, workspace_page

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright is optional")
class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        manager = sync_playwright().start()
        cls.addClassCleanup(manager.stop)
        try:
            cls.browser = manager.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        except Error as exc:
            if "doesn't exist" in str(exc) or "not found" in str(exc):
                raise unittest.SkipTest("Install Chromium or Edge to run browser tests") from exc
            raise
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page(reduced_motion="reduce")
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(5000)
        self.page.route("**/*", self.respond)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.posts = []
        self.jobs = []
        self.items = []
        # A local 1 × 1 grayscale PNG. All network traffic is intercepted.
        self.png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                                    "+A8AAQUBAScY42YAAAAASUVORK5CYII=")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def respond(self, route):
        path = urlsplit(route.request.url).path
        if route.request.method == "POST":
            self.posts.append(path)
        if path in ("/", "/video"):
            return route.fulfill(content_type="text/html; charset=utf-8", body=workspace_page(video=path == "/video"))
        if path.startswith("/assets/"):
            return route.fulfill(path=WEB / path.removeprefix("/assets/"))
        if path.startswith("/library/") or path.startswith("/queue/"):
            return route.fulfill(content_type="image/png", body=self.png)
        data = {
            "/queue": {"jobs": self.jobs},
            "/status": {"ready": True},
            "/library": {"items": self.items},
            "/models": {"state": "idle", "missing": 1, "missing_bytes": 1000000000},
            "/video/models": {"state": "idle"},
            "/video/history": {"items": []},
            "/video/status": {"message": "Engine ready", "modes": {"relay": True},
                              "presets": {"relay": {"label": "Relay", "badge": "2×", "detail": "Double",
                                                    "scale": 2, "fps_factor": 1}}},
        }
        if path == "/models/download":
            return route.fulfill(status=403, body="Only the server PC can download models.")
        if path == "/jobs/test/cancel":
            self.jobs[0]["state"] = "cancelled"
            return route.fulfill(json={"cancelling": True})
        if path == "/upload":
            return route.fulfill(json={"image": "photo.png"})
        if path == "/video/upload":
            return route.fulfill(json={"source": "clip.mp4", "width": 4, "height": 2, "fps": 24, "duration": 2})
        if path == "/video/jobs":
            return route.fulfill(json={"id": "video"})
        if path == "/video/jobs/video":
            return route.fulfill(json={"state": "cancelled", "message": "Test completed"})
        if path in data:
            return route.fulfill(json=data[path])
        return route.fulfill(status=404, body="Unavailable")

    def test_escape_closes_analytics_without_cancelling_the_job(self):
        self.jobs.append({"id": "test", "state": "running", "created": 1, "image": "photo.png", "factor": "2"})
        self.page.goto("http://xync.test/")
        self.page.wait_for_selector("#cancel-run:enabled")
        self.page.click("#analytics-open")
        self.page.keyboard.down("Escape")
        self.page.wait_for_selector(".modal", state="detached")
        self.page.keyboard.down("Escape")  # Repeated keydown before the key is released.
        self.page.keyboard.up("Escape")
        self.assertTrue(self.page.locator("#analytics-open:focus").count())
        self.assertTrue(self.page.is_enabled("#cancel-run"))
        self.assertNotIn("/jobs/test/cancel", self.posts)
        self.page.keyboard.press("Escape")
        self.page.wait_for_selector(".queue-job[data-state=cancelled]")
        self.assertEqual(self.posts, ["/jobs/test/cancel"])

    def test_analytics_focus_wraps_and_returns_to_opener(self):
        data = {"totals": {"upscales": 1}, "cutout": {}, "recent": [], "storage": {"files": 1, "bytes": 20},
                "by_day": [{"day": "2026-01-01", "upscale": 1, "cutout": 0}],
                "by_factor": {factor: {"count": int(factor == "2")} for factor in ("1", "2", "4")}}
        self.page.route("**/analytics", lambda route: route.fulfill(json=data))
        self.page.goto("http://xync.test/")
        self.page.focus("#analytics-open")
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(".chart-col")
        for key, focus in (("Shift+Tab", ".chart-col"), ("Tab", ".modal button"),
                           ("Tab", ".chart-col"), ("Tab", ".modal button")):
            self.page.keyboard.press(key)
            self.assertTrue(self.page.locator(focus + ":focus").count())
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector("#analytics-open:focus")
        self.page.click("#analytics-open")
        self.page.wait_for_selector(".modal")
        self.page.mouse.click(8, 8)
        self.page.wait_for_selector("#analytics-open:focus")

    def test_switch_tool_while_restoring_job(self):
        self.jobs.append({"id": "test", "state": "running", "created": 1, "image": "photo.png", "factor": "2"})
        pending = []
        self.page.route("**/queue/test/source", lambda route: pending.append(route))
        self.page.goto("http://xync.test/")
        self.page.wait_for_selector("#canvas-progress")
        self.page.click("#tool-background")
        pending.pop().fulfill(content_type="image/png", body=self.png)
        self.page.wait_for_function("() => document.querySelector('#original').naturalWidth === 1")
        self.page.wait_for_selector("#run:enabled")
        self.assertTrue(self.page.is_hidden("#canvas-progress"))
        self.assertEqual(self.page.get_attribute("#tool-background", "aria-selected"), "true")
        self.page.click("#tool-upscale")
        self.page.wait_for_selector("#cancel-run:enabled")

    def test_retry_legacy_queue_item_uses_bf16(self):
        self.jobs.append({"id": "old", "state": "failed", "created": 1, "image": "photo.png",
                          "factor": "4", "creativity": 6, "checkpoint": "int8"})
        self.page.route("**/status", lambda route: route.fulfill(json={"ready": True, "int8": True}))
        self.page.route("**/jobs", lambda route: route.fulfill(json={"id": "retry"}))
        self.page.goto("http://xync.test/")
        self.page.click(".queue-open")
        with self.page.expect_request("**/jobs") as submitted:
            self.page.click("#run:enabled")
        body = submitted.value.post_data_json
        self.assertEqual(body["checkpoint"], "bf16")
        self.assertEqual((body["image"], body["factor"], body["creativity"]), ("photo.png", "4", 6))
        self.assertEqual(self.page.locator("#int8-option, #use-int8").count(), 0)

    def test_cancel_during_mask_upload_prevents_submission(self):
        pending = []
        self.page.route("**/mask", lambda route: pending.append(route))
        self.page.goto("http://xync.test/")
        data = self.page.evaluate("document.createElement('canvas').toDataURL().split(',')[1]")
        self.page.set_input_files("#media-file", {"name": "photo.png", "mimeType": "image/png",
                                                  "buffer": base64.b64decode(data)})
        self.page.wait_for_selector("#run:enabled")
        self.page.click("#protect + .track")
        self.page.click("#dropzone")
        self.page.click("#finish-mask")
        with self.page.expect_request("**/mask"):
            self.page.click("#run")
        self.page.click("#cancel-run")
        pending.pop().fulfill(json={"mask": "mask.png"})
        self.page.wait_for_selector("#run:enabled")
        self.assertEqual(self.posts, ["/upload"])
        self.assertIn("cancelled", self.page.inner_text("#status"))

    def test_history_scale_and_hidden_mask_validation(self):
        self.page.add_init_script("""
            localStorage.setItem("xync.prefs", "null");
            localStorage.setItem("xync.history.firstPage.v2", "[null]");
        """)
        self.items.append({"name": "sample.png", "kind": "upscale", "source": "photo.png",
                           "factor": "2", "width": 2, "height": 2, "source_size": [1, 1]})
        self.page.goto("http://xync.test/")
        self.page.click(".history-item")
        self.page.wait_for_selector("#result")
        self.page.click('input[name="factor"][value="4"] + span')
        self.assertEqual(self.page.inner_text("#target-size"), "Output 4 × 4")
        self.assertIn("2 × 2", self.page.inner_text("#dimensions"))
        self.page.click("#protect + .track")
        self.page.fill("#feather", "")
        self.assertFalse(self.page.eval_on_selector("#settings", "form => form.checkValidity()"))
        self.page.click("#tool-background")
        self.assertTrue(self.page.eval_on_selector("#settings", "form => form.checkValidity()"))

    def test_numeric_preferences_and_older_history_settings(self):
        self.page.add_init_script('localStorage.setItem("xync.prefs", JSON.stringify({factor: 4, creativity: 0}))')
        item = {"kind": "upscale", "source": "photo.png", "width": 2, "height": 2, "source_size": [1, 1]}
        self.items = [{**item, "name": "old.png", "factor": 3, "creativity": -1},
                      {**item, "name": "valid.png", "factor": 1, "creativity": 7}]
        self.page.goto("http://xync.test/")
        for name, factor, creativity in (("old.png", "4", "0"), ("valid.png", "1", "7")):
            self.page.click(f'[data-name="{name}"]')
            self.page.wait_for_selector(f'#result[src*="{name}"]')
            self.assertEqual(self.page.input_value('input[name="factor"]:checked'), factor)
            self.assertEqual(self.page.input_value("#creativity"), creativity)

    def test_manual_photo_adjustment_preview_and_save(self):
        self.items.append({"name": "sample.png", "kind": "upscale", "width": 1, "height": 1})
        requests = []

        def edit(route):
            payload = route.request.post_data_json
            requests.append(payload)
            if payload["preview"]:
                return route.fulfill(content_type="image/png", body=self.png)
            item = {"name": "edited.png", "kind": "retouched", "width": 1, "height": 1}
            self.items.insert(0, item)
            return route.fulfill(json=item)

        self.page.route("**/sample.png/photo", edit)
        self.page.goto("http://xync.test/")
        self.assertEqual(self.page.locator(".tool-tabs button").all_text_contents(), ["Upscale", "Remove background"])
        self.page.click(".history-item")
        self.page.click("#photo-retouch")
        self.page.wait_for_selector("#photo-after")
        self.page.fill('[aria-label="Exposure value"]', "25")
        self.page.click("#photo-save:enabled")
        self.page.wait_for_selector('[data-name="edited.png"]')
        self.assertEqual([body["preview"] for body in requests[-2:]], [True, False])
        for body in requests[-2:]:
            self.assertEqual(body["mode"], "retouch")
            self.assertEqual(body["settings"]["exposure"], 25)
            self.assertEqual(set(body), {"mode", "preview", "settings", "face_color", "cleanup", "color_intensity", "base"})

    def test_model_download_denied(self):
        self.page.goto("http://xync.test/")
        self.page.click(".xync-models")
        self.page.wait_for_selector(".xync-models--error:enabled")
        self.assertIn("Only the server PC", self.page.get_attribute(".xync-models", "title"))

    def test_video_works_without_storage(self):
        self.page.add_init_script("""Object.defineProperty(window, "sessionStorage", {
            get() { throw new DOMException("Storage disabled", "SecurityError") }
        })""")
        self.page.goto("http://xync.test/video")
        self.page.wait_for_selector("#video-modes label")
        self.assertEqual(self.page.inner_text("#engine"), "Engine ready")
        self.page.set_input_files("#media-file", {"name": "clip.mp4", "mimeType": "video/mp4", "buffer": b"mock"})
        self.page.click("#run")
        self.page.wait_for_selector("#status:text('Test completed')")
        self.assertTrue(self.page.is_enabled("#run"))

    def test_preview_controls_fit(self):
        self.items.append({"name": "sample.png", "kind": "upscale", "source": "photo.png",
                           "factor": "2", "width": 2, "height": 2})
        for width in (375, 800, 1024):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 750})
                self.page.goto("http://xync.test/")
                self.page.click(".history-item")
                self.page.wait_for_selector("#result")
                self.assertTrue(self.page.evaluate("""() => {
                    const box = id => document.getElementById(id).getBoundingClientRect();
                    return box('zoom-out').left >= box('dropzone').left &&
                           box('split').right <= box('dropzone').right &&
                           (innerWidth <= 760 || box('run').bottom <= innerHeight)
                }"""))
