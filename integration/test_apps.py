import os
import shutil
import signal
import time
import unittest
from pathlib import Path

from support import (
    HERE, DesktopTestCase, ToolError, evaluate, find_window, in_front, use_window, wait_for)

GREEN, BLUE = "#00ff00", "#0000ff"


class WebTests(DesktopTestCase):
    """Browsers and Electron apps offer their controls when open_app starts them."""

    def install(self, name, program, options, categories):
        if not shutil.which(program):
            self.skipTest(f"{program} is not installed")
        folder = Path(os.environ["HOME"], ".local/share/applications")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"test.{program}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec={program} {options}\n"
            f"Categories={categories}\n")

    def titles(self):
        return evaluate("global.get_window_actors().map(a => a.meta_window.title)")

    def lists(self, app, label):
        try:
            return label in self.server("list_elements", app=app)
        except ToolError as error:
            self.assertIn("still starting", str(error))
            return False

    def close(self, wm_class):
        for pid in evaluate("global.get_window_actors().map(a => a.meta_window)"
                            f".filter(w => w.get_wm_class() === '{wm_class}').map(w => w.get_pid())"):
            os.kill(pid, signal.SIGTERM)

    def test_a_web_page_in_the_background(self):
        self.install("Test Browser", "google-chrome-stable",
                     f"--no-first-run --password-store=basic --no-default-browser-check {HERE / 'page.html'}", "Network;WebBrowser;")
        _, user = self.window("test.blue", "Blue", 1000, 700, BLUE)
        use_window("Blue")
        self.server("start_session")
        self.addCleanup(self.close, "google-chrome")
        self.server("open_app", name="Test Browser")
        wait_for(lambda: any("Test page" in title for title in self.titles()), 20)
        time.sleep(3)
        self.assertEqual(in_front(), "Blue")
        self.server("press", element=self.server.element("Chrome", "Press me"))
        wait_for(lambda: any("Pressed" in title for title in self.titles()))
        self.assertEqual(in_front(), "Blue")
        self.assertEqual(user(), [])

        self.assertIn("(click it and use type_text)",
                      self.server("list_elements", app="Chrome", containing="your name"))
        window = next(number for name, number in self.server.windows().items() if "Chrome" in name)
        x, y = self.server("screenshot", window=window).find(GREEN)
        self.server("click", x=x, y=y)
        self.server("type_text", text="Ada")
        wait_for(lambda: any("Hello Ada" in title for title in self.titles()))

    def test_a_code_editor(self):
        self.install("Test Editor", "code", "--new-window --password-store=basic", "Development;IDE;")
        self.addCleanup(self.close, "com.microsoft.VSCode")
        self.server("start_session")
        self.server("open_app", name="Test Editor")
        wait_for(lambda: self.lists("Visual Studio Code", "Explorer"), 30)
        window = self.server.windows()["Visual Studio Code"]
        width, height = self.server("screenshot", window=window).size
        self.server("click", x=width // 2, y=height - 60)
        with self.assertRaisesRegex(ToolError, "Typing in Visual Studio Code is not allowed"):
            self.server("type_text", text="ls")


class ZoomTests(DesktopTestCase):
    def test_small_things_get_bigger_and_clicks_still_fit(self):
        _, app = self.window("test.green", "Green", 700, 500, GREEN)
        self.server("start_session")
        window = self.server.windows()["test.green"]
        self.server("screenshot", window=window)
        self.assertEqual(self.server("zoom", x=300, y=100, width=100, height=50).size, (400, 200))
        self.server("click", x=350, y=150)
        wait_for(lambda: app() == ["pressed"])


@unittest.skipUnless(evaluate("Main.layoutManager.monitors.length") > 1,
                     'needs TEST_MONITORS="1280x800 1024x768"')
class MonitorTests(DesktopTestCase):
    def setUp(self):
        super().setUp()
        _, self.app = self.window("test.green", "Green", 500, 400, GREEN)
        self.window("claude.test", "Claude", 500, 400, "#ff0000")
        self.monitors = sorted(evaluate("Main.layoutManager.monitors.map(({x, y, width, height}) => [x, y, width, height])"))
        self.x, self.y, *_ = self.monitors[1]
        evaluate(f"{find_window('Green')}.move_frame(true, {self.x + 100}, {self.y + 100}); 0")
        time.sleep(0.5)
        self.server("start_session")
        self.window_id = self.server.windows()["test.green"]
        self.server("screenshot", window=self.window_id)

    def test_each_monitor_can_be_seen(self):
        self.assertIsNone(self.server("screenshot").find(GREEN))
        for number, (_, _, width, height) in enumerate(self.monitors, 1):
            self.assertEqual(self.server("screenshot", monitor=number).size, (width, height))
        self.assertTrue(self.server("screenshot", monitor=2).find(GREEN))
        with self.assertRaisesRegex(ToolError, "The user shares 2"):
            self.server("screenshot", monitor=3)

    def test_clicks_land_on_the_other_monitor(self):
        before = evaluate("global.get_pointer().slice(0, 2)")
        self.server("screenshot", monitor=2)
        self.server("click", x=350, y=250)
        self.server("screenshot", window=self.window_id)
        self.server("click", x=250, y=150)
        wait_for(lambda: self.app() == ["pressed"] * 2)
        self.assertEqual(evaluate("global.get_pointer().slice(0, 2)"), before)


if __name__ == "__main__":
    unittest.main()
