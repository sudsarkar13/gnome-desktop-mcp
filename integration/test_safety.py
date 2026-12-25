import time
import unittest

from gi.repository import Gio, GLib

from support import (
    DesktopTestCase, Server, ToolError, evaluate, find_window, shell, stop_sharing, use_window, wait_for)

GREEN, BLUE, RED = "#00ff00", "#0000ff", "#ff0000"


class PermissionTests(DesktopTestCase):
    def test_an_app_is_asked_about_once(self):
        self.server("start_session")
        self.window("test.green", "Green", colour=GREEN)
        listing = self.server("list_windows")
        self.assertIn("test.green: (the user has not been asked yet)", listing)
        self.assertNotIn("Green", listing)
        window = self.server.windows()["test.green"]
        self.assertTrue(self.server("screenshot", window=window).find(GREEN))
        self.server("screenshot", window=window)
        self.server("list_elements", app="Green")
        self.assertEqual(self.questions(), ["Let Claude use test.green?"])
        self.assertIn("test.green: 'Green'", self.server("list_windows"))

    def test_a_refused_app_stays_refused(self):
        self.answer("Don't allow")
        _, log = self.window("test.green", "Green", colour=GREEN)
        self.server("start_session")
        for _ in range(2):
            with self.assertRaisesRegex(ToolError, "did not allow test.green"):
                self.server("list_elements", app="Green")
        self.assertEqual(len(self.questions()), 1)
        self.assertIsNone(self.server("screenshot").find(GREEN))
        with self.assertRaisesRegex(ToolError, "no app the user allowed"):
            self.server("click", x=640, y=400)
        self.assertEqual(log(), [])

    def test_an_installed_app_can_be_opened_and_used(self):
        self.server("start_session")
        self.server("open_app", name="Calculator")
        time.sleep(1)
        self.server("press", element=self.server.element("Calculator", "7"))
        self.assertEqual(self.questions(), ["Let Claude use Calculator?"])

    def test_a_terminal_can_be_clicked_but_not_typed_in(self):
        self.server("start_session")
        self.server("open_app", name="Terminal")
        window = wait_for(lambda: self.server.windows().get("Terminal"))
        width, height = self.server("screenshot", window=window).size
        self.server("click", x=width // 2, y=height // 2)
        for tool, arguments in (("type_text", {"text": "ls\n"}), ("press_key", {"keys": "Enter"})):
            with self.assertRaisesRegex(ToolError, "Typing in Terminal is not allowed"):
                self.server(tool, **arguments)
        self.assertEqual(self.questions(), ["Let Claude use Terminal? It can run commands. "
                                            "Claude can click in it, but not type."])


class ClickTests(DesktopTestCase):
    def test_a_click_never_reaches_claudes_window(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        _, claude = self.window("claude.test", "Claude", 900, 600, RED)
        self.server("start_session")
        self.server("list_elements", app="Green")
        picture = self.server("screenshot")
        self.assertIsNone(picture.find(RED))
        # the middle of the Go button, under Claude's window wherever that is now
        self.server("click", x=640, y=400)
        wait_for(lambda: "pressed" in app())
        self.assertEqual(claude(), [])

    def test_an_app_that_is_not_allowed_is_not_clicked_through(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        _, other = self.window("test.blue", "Blue", 900, 600, BLUE)
        self.server("start_session")
        self.server("list_elements", app="Green")
        picture = self.server("screenshot")
        self.assertIsNone(picture.find(BLUE))
        self.assertTrue(picture.find(GREEN))
        self.server("click", x=640, y=400)
        wait_for(lambda: "pressed" in app())
        self.assertEqual(other(), [])

    def test_the_panel_is_off_limits(self):
        self.window("test.green", "Green", colour=GREEN)
        self.server("start_session")
        self.server("list_elements", app="Green")
        self.server("screenshot")
        with self.assertRaisesRegex(ToolError, "off limits"):
            self.server("click", x=640, y=8)


class TypingTests(DesktopTestCase):
    def test_typing_needs_an_allowed_app_in_front(self):
        _, app = self.window("test.green", "Green", colour=GREEN)
        self.server("start_session")
        self.server("list_elements", app="Green")
        _, claude = self.window("claude.test", "Claude", 900, 600, RED)
        use_window("Claude")
        with self.assertRaisesRegex(ToolError, "not in an app the user allowed"):
            self.server("type_text", text="hello")
        self.assertEqual(claude(), [])
        window = self.server.windows()["test.green"]
        width, _ = self.server("screenshot", window=window).size
        self.server("click", x=width // 2, y=64)
        self.server("type_text", text="hello")
        wait_for(lambda: "text hello" in app())

    def test_system_shortcuts_are_refused(self):
        self.window("test.green", "Green", colour=GREEN)
        self.server("start_session")
        self.server("list_elements", app="Green")
        for keys in ("super", "alt+F2", "alt+tab", "ctrl+alt+t"):
            with self.assertRaisesRegex(ToolError, "system shortcut"):
                self.server("press_key", keys=keys)


class SessionTests(DesktopTestCase):
    def test_closing_claudes_window_while_it_glides_is_safe(self):
        for step in ("start_session", "stop_session"):
            with self.subTest(step=step):
                claude, _ = self.window("claude.test", "Claude", 900, 600, RED)
                if step == "stop_session":
                    self.server("start_session")
                self.server.send(step)
                wait_for(lambda: evaluate(
                    f"{find_window('Claude')}.get_compositor_private().get_transition('scale-x') !== null"))
                claude.kill()
                self.server.receive()
                time.sleep(1)
                self.assertEqual(evaluate("1 + 1"), 2)
                if step == "start_session":
                    self.server("stop_session")

    def test_starting_from_the_overview(self):
        evaluate("Main.overview.show(); 0")
        self.assertEqual(self.server("start_session"), "Desktop session started.")

    def test_starting_without_animations(self):
        settings = Gio.Settings(schema_id="org.gnome.desktop.interface")
        settings.set_boolean("enable-animations", False)
        self.addCleanup(settings.set_boolean, "enable-animations", True)
        Gio.Settings.sync()
        time.sleep(0.5)
        self.window("claude.test", "Claude", 900, 600, RED)
        self.assertEqual(self.server("start_session"), "Desktop session started.")
        self.assertEqual(self.server("stop_session"), "Desktop session stopped.")

    def test_stopping_from_the_top_bar_needs_a_new_yes(self):
        self.server("start_session")
        stop_sharing()
        with self.assertRaisesRegex(ToolError, "may have stopped sharing"):
            self.server("list_windows")
        self.answer("Don't allow")
        with self.assertRaisesRegex(ToolError, "did not allow a new one"):
            self.server("start_session")
        self.answer("Allow")
        self.server("start_session")

    def test_other_programs_get_nothing_from_the_extension(self):
        def refused(*call):
            with self.assertRaisesRegex(GLib.Error, "AccessDenied"):
                shell(*call)

        refused("Begin")
        self.server("start_session")
        for call in (("Begin",), ("Windows",), ("Screen",), ("Focus",), ("End",)):
            refused(*call)
        self.server("stop_session")
        refused("Begin")

    def test_only_one_chat_at_a_time(self):
        self.server("start_session")
        other = Server()
        self.addCleanup(other.close)
        with self.assertRaisesRegex(ToolError, "Another chat"):
            other("start_session")
        self.server("list_windows")
        self.server("stop_session")
        other("start_session")
        other("stop_session")

    def test_a_crashed_chat_does_not_block_the_next(self):
        other = Server()
        other("start_session")
        other.process.kill()
        other.process.wait()
        wait_for(lambda: self.server("start_session"))


if __name__ == "__main__":
    unittest.main()
