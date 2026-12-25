import subprocess
import time
import unittest

from gi.repository import Gio, GLib

from support import (
    DesktopTestCase, Server, ToolError, evaluate, find_window, open_menu, shell, stop_sharing,
    use_window, wait_for)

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
        self.answer("Allow")  # the mouse, not the app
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
        self.assertEqual(self.questions()[0], "Let Claude use Terminal? It can run commands. "
                                              "Claude can click in it, but not type.")


class SettledTests(DesktopTestCase):
    def test_a_choice_counts_in_the_next_chat(self):
        self.window("test.green", "Green")
        self.server("set_permission", what="everything", answer="always")
        self.assertEqual(len(self.questions()), 1)
        other = Server()
        self.addCleanup(other.close)
        other("start_session")
        other("screenshot", window=other.windows()["test.green"])
        self.assertEqual(len(self.questions()), 1)
        other("set_permission", what="everything", answer="ask")
        other("screenshot", window=other.windows()["test.green"])
        self.assertEqual(len(self.questions()), 2)


class PictureTests(DesktopTestCase):
    """A picture of the whole screen shows nothing the user has not allowed."""

    def setUp(self):
        super().setUp()
        self.green, _ = self.window("test.green", "Green", 700, 500, GREEN)
        self.blue, _ = self.window("test.blue", "Blue", 500, 400, BLUE)
        self.server("start_session")
        self.server("list_elements", app="Green")
        evaluate("Main.overview.hide(); 0")
        time.sleep(0.5)

    def check(self):
        picture = self.server("screenshot")
        self.assertIsNone(picture.find(BLUE))
        self.assertTrue(picture.find(GREEN))
        return picture

    def test_the_overview(self):
        clean = self.check()
        evaluate("Main.overview.show(); 0")
        time.sleep(0.7)
        self.assertEqual(self.check().pixel(1000, 740), clean.pixel(1000, 740))
        self.assertTrue(evaluate("Main.overview.visible && Main.layoutManager.overviewGroup.opacity === 255"))

    def test_a_notification(self):
        clean = self.check()
        # like a real one, but urgent, because the test session is set to do not disturb
        subprocess.run(["notify-send", "-u", "critical", "From a friend", "Something private"], check=True)
        # it would keep the next question waiting
        self.addCleanup(evaluate, "Main.messageTray.getSources().forEach(source => source.destroy()); 0")
        wait_for(lambda: evaluate("!!Main.messageTray._banner"))
        time.sleep(0.7)
        self.assertEqual(self.check().data[100 * 1280 * 3:300 * 1280 * 3], clean.data[100 * 1280 * 3:300 * 1280 * 3])

    def test_a_menu_of_another_app(self):
        use_window("Blue")
        clean = self.check()
        open_menu(self.blue)
        self.assertGreater(evaluate("global.get_window_actors().length"), 2)
        self.assertEqual(self.check().data[60 * 1280 * 3:], clean.data[60 * 1280 * 3:])

    def test_a_menu_of_an_allowed_app_is_shown(self):
        use_window("Green")
        clean = self.check()
        open_menu(self.green)
        self.assertNotEqual(self.check().data[60 * 1280 * 3:], clean.data[60 * 1280 * 3:])

    def test_a_file_dialog_is_not_the_app_that_opened_it(self):
        self.server("press", element=self.server.element("Green", "Choose file"))
        time.sleep(3)
        self.assertIsNone(self.server("screenshot").find(BLUE))
        self.assertIn("Files: (the user has not been asked yet)", self.server("list_windows"))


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
        slow = "imports.gi.St.Settings.get().slow_down_factor = {}; 0"
        evaluate(slow.format(4))
        self.addCleanup(evaluate, slow.format(1))
        for step in ("move_mouse", "stop_session"):
            with self.subTest(step=step):
                claude, _ = self.window("claude.test", "Claude", 900, 600, RED)
                self.server("start_session")
                self.server("screenshot")
                if step == "move_mouse":
                    self.server.send(step, x=5, y=5)
                else:
                    self.server("move_mouse", x=5, y=5)
                    self.server.send(step)
                wait_for(lambda: evaluate(
                    f"{find_window('Claude')}.get_compositor_private().get_transition('scale-x') !== null"))
                claude.kill()
                self.server.receive()
                time.sleep(1)
                self.assertEqual(evaluate("1 + 1"), 2)
                if step == "move_mouse":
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
        self.server("screenshot")
        self.server("move_mouse", x=5, y=5)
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
        for call in (("Begin",), ("Windows",), ("Screen", "(ii)", 0, 0), ("Focus",), ("End",)):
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
        self.addCleanup(other.close)
        other("start_session")
        other.process.kill()
        other.process.wait()
        wait_for(lambda: self.server("start_session"))


if __name__ == "__main__":
    unittest.main()
