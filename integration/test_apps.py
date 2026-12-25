import os
import shutil
import signal
import time
import unittest

from support import (
    HERE, DesktopTestCase, ToolError, evaluate, find_window, in_front, install, use_window, wait_for)

GREEN, BLUE = "#00ff00", "#0000ff"


class WebTests(DesktopTestCase):
    """Browsers and Electron apps offer their controls when open_application starts them."""

    def install(self, name, program, options, categories):
        if not shutil.which(program):
            self.skipTest(f"{program} is not installed")
        install(f"test.{program}", name, f"{program} {options}", categories)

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
        self.start("Test Browser")
        self.addCleanup(self.close, "google-chrome")
        self.server("open_application", app="Test Browser")
        wait_for(lambda: any("Test page" in title for title in self.titles()), 20)
        time.sleep(3)
        self.assertEqual(in_front(), "Blue")
        self.server("press", element=self.server.element("Chrome", "Press me"))
        wait_for(lambda: any("Pressed" in title for title in self.titles()))
        self.assertEqual(in_front(), "Blue")
        self.assertEqual(user(), [])

        self.assertIn("(click it and use type)",
                      self.server("list_elements", app="Chrome", containing="your name"))
        window = next(number for name, number in self.server.windows().items() if "Chrome" in name)
        x, y = self.server("screenshot", window=window).find(GREEN)
        self.click(x, y)
        self.server("type", text="Ada")
        wait_for(lambda: any("Hello Ada" in title for title in self.titles()))

    def test_a_code_editor(self):
        self.install("Test Editor", "code", "--new-window --password-store=basic", "Development;IDE;")
        self.addCleanup(self.close, "com.microsoft.VSCode")
        self.start("Test Editor")
        self.server("open_application", app="Test Editor")
        wait_for(lambda: self.lists("Visual Studio Code", "Explorer"), 30)
        window = self.server.windows()["Visual Studio Code"]
        width, height = self.server("screenshot", window=window).size
        self.click(width // 2, height - 60)
        with self.assertRaisesRegex(ToolError, "Typing in Visual Studio Code is not allowed"):
            self.server("type", text="ls")


class ZoomTests(DesktopTestCase):
    def test_small_things_get_bigger_and_clicks_still_fit(self):
        _, app = self.window("test.green", "Green", 700, 500, GREEN)
        self.start("test.green")
        window = self.server.windows()["test.green"]
        self.server("screenshot", window=window)
        self.assertEqual(self.server("zoom", region=[300, 100, 400, 150]).size, (400, 200))
        self.click(350, 150)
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
        self.start("test.green")
        self.window_id = self.server.windows()["test.green"]
        self.server("screenshot", window=self.window_id)

    def test_each_monitor_can_be_seen(self):
        self.assertIsNone(self.server("screenshot").find(GREEN))
        for number, (_, _, width, height) in enumerate(self.monitors, 1):
            self.assertEqual(self.server("screenshot", monitor=number).size, (width, height))
        self.assertTrue(self.server("screenshot", monitor=2).find(GREEN))
        with self.assertRaisesRegex(ToolError, "The user shares 2"):
            self.server("screenshot", monitor=3)

    def test_windows_return_to_their_monitor(self):
        self.window("test.blue", "Blue", 400, 300, "#0000ff")
        for title in ("Claude", "Blue"):
            evaluate(f"{find_window(title)}.move_to_monitor(1); 0")
        evaluate(f"{find_window('Claude')}.maximize(); 0")
        time.sleep(1)
        places = "global.get_window_actors().map(({meta_window: w}) => [w.title, w.minimized, " \
                 "...Object.values((({x, y, width, height}) => ({x, y, width, height}))(w.get_frame_rect()))])"
        before = evaluate(places)
        self.click(250, 150)
        self.server("stop_session")
        time.sleep(1.5)
        self.assertEqual(evaluate(places), before)

    def test_clicks_land_on_the_other_monitor(self):
        before = evaluate("global.get_pointer().slice(0, 2)")
        self.server("screenshot", monitor=2)
        self.click(350, 250)
        self.server("screenshot", window=self.window_id)
        self.click(250, 150)
        wait_for(lambda: self.app() == ["pressed"] * 2)
        self.server("stop_session")
        self.assertEqual(evaluate("global.get_pointer().slice(0, 2)"), before)


if __name__ == "__main__":
    unittest.main()
