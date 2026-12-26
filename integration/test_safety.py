import subprocess
import time
import unittest

from gi.repository import Gio, GLib

from support import (
    DesktopTestCase, Server, ToolError, evaluate, find_window, install, open_menu, question, shell, stop_sharing,
    use_window, wait_for)

GREEN, BLUE, RED = "#00ff00", "#0000ff", "#ff0000"


class PermissionTests(DesktopTestCase):
    def test_an_app_is_asked_about_once(self):
        self.start()
        self.window("test.green", "Green", colour=GREEN)
        listing = self.server("list_windows")
        self.assertIn("test.green: (the user has not been asked yet)", listing)
        self.assertNotIn("Green", listing)
        window = self.server.windows()["test.green"]
        self.assertTrue(self.server("screenshot", window=window).find(GREEN))
        self.server("screenshot", window=window)
        self.server("list_elements", app="Green")
        self.assertEqual(self.questions(), [question("• Calculator", "To test."),
                                            question("• test.green", "To look at its window.")])
        self.assertIn("test.green: 'Green'", self.server("list_windows"))

    def test_several_apps_are_one_question(self):
        self.window("test.green", "Green")
        self.window("test.blue", "Blue")
        self.assertIn("You may use test.green, test.blue, Files", self.start("test.green", "test.blue", "Files"))
        for title in ("Green", "Blue"):
            self.server("list_elements", app=title)
        self.assertEqual(self.questions(), [
            question("• test.green • test.blue • Files – Can access all your files", "To test.")])

    def test_refusing_starts_nothing(self):
        self.answer("Don't allow")
        with self.assertRaisesRegex(ToolError, "did not allow test.green"):
            self.start("test.green")
        self.assertFalse(evaluate("Main.panel.statusArea.screenSharing.visible"))
        with self.assertRaisesRegex(ToolError, "No active desktop session"):
            self.server("list_windows")

    def test_a_refused_app_stays_refused(self):
        _, log = self.window("test.green", "Green", colour=GREEN)
        self.start()
        self.answer("Don't allow")
        for _ in range(2):
            with self.assertRaisesRegex(ToolError, "did not allow test.green"):
                self.server("list_elements", app="Green")
        self.assertEqual(len(self.questions()), 2)
        self.assertIn("test.green: (the user did not allow it)", self.server("list_windows"))
        self.assertIsNone(self.server("screenshot").find(GREEN))
        self.answer("Allow")  # the mouse, not the app
        with self.assertRaisesRegex(ToolError, "no app the user allowed"):
            self.click(640, 400)
        self.assertEqual(log(), [])

    def test_an_installed_app_can_be_opened_and_used(self):
        self.start("Calculator")
        self.server("open_application", app="Calculator")
        time.sleep(1)
        self.server("press", element=self.server.element("Calculator", "7"))
        self.assertEqual(self.questions(), [question("• Calculator", "To test.")])

    def test_a_terminal_can_be_clicked_but_not_typed_in(self):
        self.start("Terminal")
        self.server("open_application", app="Terminal")
        window = wait_for(lambda: self.server.windows().get("Terminal"))
        width, height = self.server("screenshot", window=window).size
        self.click(width // 2, height // 2)
        for tool, arguments in (("type", {"text": "ls\n"}), ("key", {"text": "Enter"})):
            with self.assertRaisesRegex(ToolError, "Typing in Terminal is not allowed"):
                self.server(tool, **arguments)
        with self.assertRaisesRegex(ToolError, "Only plain left clicks"):
            self.server("right_click")
        self.assertEqual(self.questions()[0], question(
            "• Terminal – Can run commands, so Claude may click in it but not type", "To test."))


class SettledTests(DesktopTestCase):
    def test_a_choice_counts_in_the_next_chat(self):
        self.window("test.green", "Green")
        self.server("set_permission", what="everything", answer="always")
        self.assertEqual(len(self.questions()), 1)
        other = Server()
        self.addCleanup(other.close)
        self.start("test.green", server=other)
        other("screenshot", window=other.windows()["test.green"])
        self.assertEqual(len(self.questions()), 1)
        other("set_permission", what="everything", answer="ask")
        other("screenshot", window=other.windows()["test.green"])
        self.assertEqual(len(self.questions()), 2)

    def test_one_app(self):
        entry = install("test.paint", "Paint")
        self.addCleanup(entry.unlink)
        self.window("test.paint", "Picture")
        self.start()
        # GNOME notices new apps after a moment
        window = wait_for(lambda: self.server.windows().get("Paint"))
        self.server("set_permission", what="paint", answer="always")
        self.server("screenshot", window=window)
        self.assertEqual(self.settled_questions()[1:], ["Let Claude always use Paint? In every chat, without asking."])
        self.server("set_permission", what="paint", answer="never")
        self.server("set_permission", what="everything", answer="always")
        with self.assertRaisesRegex(ToolError, "never wants Paint"):
            self.server("screenshot", window=window)
        self.server("set_permission", what="paint", answer="ask")
        self.server("screenshot", window=window)
        self.assertEqual(self.settled_questions()[-1], question("• Paint", "To look at its window."))

    def settled_questions(self):
        time.sleep(1)  # they are written down after they are answered
        return self.questions()


ALLOW, DECLINE = {"action": "accept", "content": {}}, {"action": "decline"}


class ChatTests(DesktopTestCase):
    """A client that can show questions gets them instead of GNOME."""

    def setUp(self):
        super().setUp()
        self.window("test.green", "Green")
        self.window("test.blue", "Blue")

    def test_answers_in_the_chat(self):
        self.server.ask_in_chat(ALLOW, DECLINE, ALLOW, ALLOW)
        self.start("test.green")
        windows = self.server.windows()
        width, height = self.server("screenshot", window=windows["test.green"]).size
        with self.assertRaisesRegex(ToolError, "did not allow"):
            self.server("screenshot", window=windows["test.blue"])
        self.click(width // 2, height // 2)
        self.server("set_permission", what="test.green", answer="always")
        self.assertEqual([asked.splitlines()[0] for asked in self.server.asked],
                         ["Claude wants to use:", "Claude wants to use:", "Claude wants full control of your screen",
                          "Let Claude always use test.green?"])
        self.server("stop_session")
        other = Server()
        self.addCleanup(other.close)
        other.ask_in_chat(DECLINE)
        self.start("test.green", server=other)
        other("screenshot", window=windows["test.green"])
        self.assertEqual(other.asked, [])
        self.assertEqual(self.questions(), [])

    def test_a_chat_that_shows_nothing(self):
        self.server.ask_in_chat({"action": "cancel"})
        self.start("test.green")
        time.sleep(1)
        self.assertEqual(self.questions(), [question("• test.green", "To test.")])

    def test_the_session_ends_while_waiting(self):
        self.server.ask_in_chat(ALLOW, None)
        self.start()
        self.server.send("screenshot", window=self.server.windows()["test.green"])
        with self.assertRaises(TimeoutError):
            self.server.read(2)
        stop_sharing()
        self.server.write({"id": "question-2", "result": ALLOW})
        with self.assertRaisesRegex(ToolError, "No active desktop session"):
            self.server.receive()


class PictureTests(DesktopTestCase):
    """A picture of the whole screen shows nothing the user has not allowed."""

    def setUp(self):
        super().setUp()
        self.green, _ = self.window("test.green", "Green", 700, 500, GREEN)
        self.blue, _ = self.window("test.blue", "Blue", 500, 400, BLUE)
        self.start("test.green")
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
        self.server.send("screenshot", window=self.server.windows()["Files"])
        self.assertEqual(self.server.read()["content"][0]["text"], "The user was just asked and allowed Files.")
        time.sleep(1)  # it is written down after it is answered
        self.assertEqual(self.questions()[-1], question(
            "• Files – Can access all your files", "To look at the window that test.green opened."))
        self.assertIn("button", self.server("list_elements", app="Files"))


class ClickTests(DesktopTestCase):
    def test_a_click_never_reaches_claudes_window(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        _, claude = self.window("claude.test", "Claude", 900, 600, RED)
        self.start("test.green")
        picture = self.server("screenshot")
        self.assertIsNone(picture.find(RED))
        # the middle of the Go button, under Claude's window wherever that is now
        self.click(640, 400)
        wait_for(lambda: "pressed" in app())
        self.assertEqual(claude(), [])

    def test_an_app_that_is_not_allowed_is_not_clicked_through(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        _, other = self.window("test.blue", "Blue", 900, 600, BLUE)
        self.start("test.green")
        picture = self.server("screenshot")
        self.assertIsNone(picture.find(BLUE))
        self.assertTrue(picture.find(GREEN))
        self.click(640, 400)
        wait_for(lambda: "pressed" in app())
        self.assertEqual(other(), [])

    def test_the_panel_is_off_limits(self):
        self.window("test.green", "Green", colour=GREEN)
        self.start("test.green")
        self.server("screenshot")
        with self.assertRaisesRegex(ToolError, "off limits"):
            self.click(640, 8)


    def test_the_other_mouse_and_keyboard_tools(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        self.start("test.green")
        width, _ = self.server("screenshot", window=self.server.windows()["test.green"]).size
        go, field = [width // 2, 150], [width // 2, 64]
        self.server("request_full_control", reason="To test.")
        self.server("double_click", coordinate=go)
        self.server("mouse_move", coordinate=go)
        self.assertEqual(self.server("cursor_position"), f"X={go[0]},Y={go[1]}")
        self.server("left_click")
        self.server("left_mouse_down")
        self.server("left_mouse_up")
        wait_for(lambda: app() == ["pressed"] * 4)
        self.server("left_click", coordinate=field)
        self.server("type", text="abc")
        self.server("triple_click", coordinate=field)
        self.server("type", text="d")
        self.server("key", text="e", repeat=2)
        self.server("hold_key", text="shift+f", duration=0.1)
        wait_for(lambda: app()[-1].lower() == "text deef")

    def test_several_actions_in_one_call(self):
        _, app = self.window("test.green", "Green", 900, 600, GREEN)
        self.start("test.green")
        window = self.server.windows()["test.green"]
        width, _ = self.server("screenshot", window=window).size
        self.server("request_full_control", reason="To test.")
        self.server.send("computer_batch", actions=[
            {"action": "left_click", "coordinate": [width // 2, 64]}, {"action": "type", "text": "hello"},
            {"action": "screenshot", "window": window}, {"action": "left_click", "coordinate": [width, 64]},
            {"action": "left_click", "coordinate": [width // 2, 150]}])
        result = self.server.read()
        self.assertTrue(result["isError"])
        self.assertEqual([block["type"] for block in result["content"]], ["text", "text", "image"] + ["text"] * 3)
        self.assertIn("outside", result["content"][-2]["text"])
        self.assertIn("Not executed", result["content"][-1]["text"])
        wait_for(lambda: "text hello" in app())
        self.assertNotIn("pressed", app())


class TypingTests(DesktopTestCase):
    def test_typing_needs_an_allowed_app_in_front(self):
        _, app = self.window("test.green", "Green", colour=GREEN)
        self.start("test.green")
        _, claude = self.window("claude.test", "Claude", 900, 600, RED)
        use_window("Claude")
        with self.assertRaisesRegex(ToolError, "not in an app the user allowed"):
            self.server("type", text="hello")
        self.assertEqual(claude(), [])
        window = self.server.windows()["test.green"]
        width, _ = self.server("screenshot", window=window).size
        self.click(width // 2, 64)
        self.server("type", text="hello")
        wait_for(lambda: "text hello" in app())

    def test_system_shortcuts_are_refused(self):
        self.window("test.green", "Green", colour=GREEN)
        self.start("test.green")
        for keys in ("super", "alt+F2", "alt+tab", "ctrl+alt+t"):
            with self.assertRaisesRegex(ToolError, "system shortcut"):
                self.server("key", text=keys)


class SessionTests(DesktopTestCase):
    def test_closing_claudes_window_while_it_glides_is_safe(self):
        slow = "imports.gi.St.Settings.get().slow_down_factor = {}; 0"
        evaluate(slow.format(4))
        self.addCleanup(evaluate, slow.format(1))
        for step in ("mouse_move", "stop_session"):
            with self.subTest(step=step):
                claude, _ = self.window("claude.test", "Claude", 900, 600, RED)
                self.start()
                self.server("screenshot")
                self.server("request_full_control", reason="To test.")
                if step == "mouse_move":
                    self.server.send(step, coordinate=[5, 5])
                else:
                    self.server("mouse_move", coordinate=[5, 5])
                    self.server.send(step)
                wait_for(lambda: evaluate(
                    f"{find_window('Claude')}.get_compositor_private().get_transition('scale-x') !== null"))
                claude.kill()
                self.server.receive()
                time.sleep(1)
                self.assertEqual(evaluate("1 + 1"), 2)
                if step == "mouse_move":
                    self.server("stop_session")

    def test_starting_from_the_overview(self):
        evaluate("Main.overview.show(); 0")
        self.assertIn("You may use Calculator", self.start())

    def test_starting_without_animations(self):
        settings = Gio.Settings(schema_id="org.gnome.desktop.interface")
        settings.set_boolean("enable-animations", False)
        self.addCleanup(settings.set_boolean, "enable-animations", True)
        Gio.Settings.sync()
        time.sleep(0.5)
        self.window("claude.test", "Claude", 900, 600, RED)
        self.assertIn("You may use Calculator", self.start())
        self.server("screenshot")
        self.server("request_full_control", reason="To test.")
        self.server("mouse_move", coordinate=[5, 5])
        self.assertEqual(self.server("stop_session"), "Desktop session stopped.")

    def test_stopping_from_the_top_bar_needs_a_new_yes(self):
        self.start()
        stop_sharing()
        with self.assertRaisesRegex(ToolError, "may have stopped sharing"):
            self.server("list_windows")
        self.answer("Don't allow")
        with self.assertRaisesRegex(ToolError, "did not allow Calculator"):
            self.start()
        self.answer("Allow")
        self.start()

    def test_stopping_the_chat_stops_a_batch(self):
        self.start()
        self.server.send("computer_batch", actions=[{"action": "wait", "duration": 60}, {"action": "list_windows"}])
        time.sleep(0.5)
        self.server.write({"method": "notifications/cancelled", "params": {"requestId": self.server.number}})
        texts = [block["text"] for block in self.server.read(5)["content"]]
        self.assertEqual(texts[0], "wait: Error: The user stopped this.")
        self.assertIn("Not executed", texts[1])
        self.server("list_windows")

    def test_other_programs_get_nothing_from_the_extension(self):
        def refused(*call):
            with self.assertRaisesRegex(GLib.Error, "AccessDenied"):
                shell(*call)

        refused("Begin")
        self.start()
        for call in (("Begin",), ("Windows",), ("Screen", "(ii)", 0, 0), ("Focus",), ("End",)):
            refused(*call)
        self.server("stop_session")
        refused("Begin")

    def test_only_one_chat_at_a_time(self):
        self.start()
        other = Server()
        self.addCleanup(other.close)
        with self.assertRaisesRegex(ToolError, "Another chat"):
            self.start(server=other)
        self.server("list_windows")
        self.server("stop_session")
        self.start(server=other)
        other("stop_session")

    def test_a_crashed_chat_does_not_block_the_next(self):
        other = Server()
        self.addCleanup(other.close)
        self.start(server=other)
        other.process.kill()
        other.process.wait()
        wait_for(self.start)


if __name__ == "__main__":
    unittest.main()
