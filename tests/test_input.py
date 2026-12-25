import json
import unittest
from unittest import mock

import server
from server import DesktopError, KEYS

from .helpers import active_desktop, idle_desktop, open_window, quiet_time

MOTION = "NotifyPointerMotionAbsolute"
BUTTON = "NotifyPointerButton"
AXIS = "NotifyPointerAxisDiscrete"
KEY = "NotifyKeyboardKeysym"
LEFT, RIGHT = 0x110, 0x111


class InputTestCase(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        self.notify = mock.patch.object(self.desktop, "_notify").start()
        self.user_pointer = (10.0, 20.0)
        self.shell_calls = []
        self.windows = [open_window()]
        self.under_pointer = self.with_keyboard = "calc"
        mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        self.shell_calls.append((method, args))
        if method == "Pointer":
            return self.user_pointer
        if method == "Windows":
            return (json.dumps(self.windows),)
        if method in ("At", "Focus"):
            app = self.under_pointer if method == "At" else self.with_keyboard
            return (json.dumps({"app": app, "name": app}),)
        if method == "Raise" and args[0] == 1:
            self.under_pointer = "calc"
        return None

    def sent(self, method):
        return [call.args[2:] for call in self.notify.call_args_list if call.args[0] == method]


class CoordinateTests(InputTestCase):
    def test_screenshot_pixels_map_onto_the_screen(self):
        self.assertEqual(self.desktop._point(0, 0), (0, 0))
        self.assertEqual(self.desktop._point(100, 50), (200, 100))

    def test_window_screenshots_are_offset(self):
        self.desktop.view = (300, 100, 400, 200, 800, 400)
        self.assertEqual(self.desktop._point(400, 200), (500, 200))

    def test_needs_a_screenshot_first(self):
        self.desktop.view = None
        with self.assertRaisesRegex(DesktopError, "Take a screenshot first"):
            self.desktop._point(1, 1)

    def test_points_outside_the_screenshot_are_refused(self):
        for x, y in ((500, 0), (0, 250), (-1, 0), (0, -1)):
            with self.subTest(x=x, y=y):
                with self.assertRaisesRegex(DesktopError, "outside"):
                    self.desktop._point(x, y)


class ClickTests(InputTestCase):
    def test_click_moves_presses_and_puts_the_pointer_back(self):
        self.desktop.click(100, 50)
        self.assertEqual(self.sent(MOTION), [(42, 200, 100)] * 2 + [(42, 10.0, 20.0)])
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])
        self.assertIn(("Point", (200, 100, False)), self.shell_calls)

    def test_pointer_is_not_moved_back_if_its_position_is_unknown(self):
        self.user_pointer = None
        self.desktop.click(100, 50)
        self.assertEqual(self.sent(MOTION), [(42, 200, 100)] * 2)

    def test_right_button(self):
        self.desktop.click(1, 1, button="right")
        self.assertEqual(self.sent(BUTTON), [(RIGHT, 1), (RIGHT, 0)])

    def test_unknown_button_is_refused_before_anything_happens(self):
        with self.assertRaisesRegex(DesktopError, "Unknown button"):
            self.desktop.click(1, 1, button="side")
        self.notify.assert_not_called()

    def test_click_count_is_kept_between_one_and_three(self):
        for count, presses in ((0, 1), (2, 2), (9, 3)):
            with self.subTest(count=count):
                self.notify.reset_mock()
                self.desktop.click(1, 1, count=count)
                self.assertEqual(len(self.sent(BUTTON)), presses * 2)

    def test_click_outside_the_screenshot_does_nothing(self):
        with self.assertRaises(DesktopError):
            self.desktop.click(900, 900)
        self.notify.assert_not_called()

    def test_click_needs_a_session(self):
        self.desktop.session = None
        with self.assertRaisesRegex(DesktopError, "No active desktop session"):
            self.desktop.click(1, 1)
        self.notify.assert_not_called()

    def test_move_does_not_click(self):
        self.desktop.move(100, 50)
        self.assertEqual(self.sent(MOTION), [(42, 200, 100)])
        self.assertEqual(self.sent(BUTTON), [])


class GuardTests(InputTestCase):
    """The real mouse and keyboard only ever reach apps the user allowed."""

    def test_an_app_covered_by_something_private_is_brought_forward(self):
        for cover in ("claude-desktop", "bank"):
            with self.subTest(cover=cover):
                self.under_pointer = cover
                self.desktop.click(100, 50)
                self.assertIn(("Raise", (1,)), self.shell_calls)
                self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])
                self.notify.reset_mock()

    def refused(self):
        with self.assertRaisesRegex(DesktopError, "no app the user allowed"):
            self.desktop.click(100, 50)
        self.assertEqual(self.sent(BUTTON), [])

    def test_a_point_without_an_allowed_app_is_refused(self):
        self.under_pointer = "bank"
        self.windows = [open_window(2, "bank")]
        self.refused()

    def test_a_system_prompt_in_front_is_refused(self):
        self.under_pointer = "gnome-shell"
        self.windows = [open_window(2)]  # raising it changes nothing
        self.refused()

    def test_an_app_on_another_workspace_is_not_raised(self):
        self.under_pointer = "bank"
        self.windows = [open_window(showing=False)]
        self.refused()
        self.assertNotIn(("Raise", (1,)), self.shell_calls)

    def test_after_a_window_screenshot_only_that_window_counts(self):
        self.under_pointer = "bank"
        self.windows = [open_window(1), open_window(2)]
        self.desktop.view_window = 1
        self.desktop.click(100, 50)
        self.assertIn(("Raise", (1,)), self.shell_calls)

    def test_something_opening_under_the_pointer_stops_the_click(self):
        with mock.patch.object(self.desktop, "_app_at", side_effect=["calc", "calc"] + ["gnome-shell"] * 2):
            self.refused()

    def test_typing_needs_an_allowed_app(self):
        for app in ("bank", "gnome-shell", "claude-desktop"):
            with self.subTest(app=app):
                self.with_keyboard = app
                with self.assertRaisesRegex(DesktopError, "not in an app the user allowed"):
                    self.desktop.type_text("a")
                with self.assertRaisesRegex(DesktopError, "not in an app the user allowed"):
                    self.desktop.press_key("Enter")
        self.assertEqual(self.sent(KEY), [])

    def test_typing_stops_when_the_keyboard_moves_elsewhere(self):
        with mock.patch.object(self.desktop, "_check_focus", side_effect=[None, None, DesktopError("moved")]):
            with self.assertRaises(DesktopError):
                self.desktop.type_text("abc")
        self.assertEqual(self.sent(KEY), [(ord("a"), 1), (ord("a"), 0)])

    def test_no_typing_where_commands_run(self):
        with mock.patch.object(server, "runs_commands", return_value=True):
            with self.assertRaisesRegex(DesktopError, "can run commands"):
                self.desktop.type_text("ls")
            self.desktop.click(100, 50)
        self.assertEqual(self.sent(KEY), [])

    def test_system_shortcuts_are_refused(self):
        for keys in ("super", "Super+a", "alt+F2", "alt+Tab", "ctrl+alt+t", "Print"):
            with self.subTest(keys=keys):
                with self.assertRaisesRegex(DesktopError, "system shortcut"):
                    self.desktop.press_key(keys)
        self.assertEqual(self.sent(KEY), [])

    def test_app_shortcuts_are_fine(self):
        for keys in ("ctrl+c", "alt+f", "F2", "Escape", "ctrl+Tab"):
            with self.subTest(keys=keys):
                self.assertFalse(server.is_system_shortcut(keys))


class DragTests(InputTestCase):
    def test_drag_holds_the_button_from_start_to_end(self):
        self.desktop.drag(0, 0, 100, 50)
        calls = [(call.args[0], call.args[2:]) for call in self.notify.call_args_list]
        pressed = calls.index((BUTTON, (LEFT, 1)))
        released = calls.index((BUTTON, (LEFT, 0)))
        self.assertLess(pressed, released)
        steps = [args for method, args in calls[pressed:released] if method == MOTION]
        self.assertEqual(len(steps), 10)
        self.assertEqual(steps[-1], (42, 200, 100))

    def test_bad_target_is_refused_before_anything_happens(self):
        with self.assertRaises(DesktopError):
            self.desktop.drag(0, 0, 9999, 0)
        self.notify.assert_not_called()

    def test_button_is_released_when_the_drag_fails(self):
        # the first two moves belong to arriving at the start point
        with mock.patch.object(self.desktop, "move", side_effect=[None, None, DesktopError("lost")]):
            with self.assertRaises(DesktopError):
                self.desktop.drag(0, 0, 100, 50)
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])


class ScrollTests(InputTestCase):
    def test_directions_use_the_right_axis_and_sign(self):
        for direction, step in (("up", (0, -1)), ("down", (0, 1)),
                                ("left", (1, -1)), ("right", (1, 1))):
            with self.subTest(direction=direction):
                self.notify.reset_mock()
                self.desktop.scroll(1, 1, direction, amount=2)
                self.assertEqual(self.sent(AXIS), [step, step])

    def test_amount_is_kept_between_one_and_twenty(self):
        for amount, steps in ((0, 1), (99, 20)):
            with self.subTest(amount=amount):
                self.notify.reset_mock()
                self.desktop.scroll(1, 1, "down", amount=amount)
                self.assertEqual(len(self.sent(AXIS)), steps)

    def test_unknown_direction_is_refused(self):
        with self.assertRaisesRegex(DesktopError, "Unknown direction"):
            self.desktop.scroll(1, 1, "sideways")
        self.notify.assert_not_called()

    def test_pointer_is_put_back_afterwards(self):
        self.desktop.scroll(1, 1, "down")
        self.assertEqual(self.sent(MOTION)[-1], (42, 10.0, 20.0))


class KeyboardTests(InputTestCase):
    def test_each_character_is_pressed_and_released(self):
        self.desktop.type_text("hi")
        self.assertEqual(self.sent(KEY), [(ord("h"), 1), (ord("h"), 0),
                                          (ord("i"), 1), (ord("i"), 0)])

    def test_the_first_key_press_of_a_session_does_nothing(self):
        self.desktop.keyboard_awake = False
        self.desktop.type_text("a")
        self.desktop.type_text("b")
        shift = KEYS["shift"]
        self.assertEqual(self.sent(KEY), [(shift, 1), (shift, 0), (ord("a"), 1), (ord("a"), 0),
                                          (ord("b"), 1), (ord("b"), 0)])

    def test_newline_is_the_enter_key(self):
        self.desktop.type_text("\n")
        self.assertEqual(self.sent(KEY), [(KEYS["enter"], 1), (KEYS["enter"], 0)])

    def test_overlong_text_is_refused(self):
        with self.assertRaisesRegex(DesktopError, "longer than"):
            self.desktop.type_text("a" * (server.MAX_TEXT + 1))
        self.notify.assert_not_called()

    def test_text_at_the_limit_is_accepted(self):
        self.desktop.type_text("a" * server.MAX_TEXT)
        self.assertEqual(len(self.sent(KEY)), 2 * server.MAX_TEXT)

    def test_a_control_character_stops_everything_before_typing(self):
        with self.assertRaises(DesktopError):
            self.desktop.type_text("ab\x01")
        self.notify.assert_not_called()

    def test_typing_stops_when_the_session_ends(self):
        with mock.patch.object(self.desktop, "_require", side_effect=[None, None, DesktopError("ended")]):
            with self.assertRaises(DesktopError):
                self.desktop.type_text("abc")
        self.assertEqual(self.sent(KEY), [(ord("a"), 1), (ord("a"), 0)])

    def test_shortcut_presses_in_order_and_releases_in_reverse(self):
        self.desktop.press_key("ctrl+shift+t")
        ctrl, shift, t = KEYS["ctrl"], KEYS["shift"], ord("t")
        self.assertEqual(self.sent(KEY), [(ctrl, 1), (shift, 1), (t, 1),
                                          (t, 0), (shift, 0), (ctrl, 0)])

    def test_held_keys_are_released_if_a_press_fails(self):
        with mock.patch.object(self.desktop, "_key", side_effect=[None, RuntimeError("boom"), None]) as key:
            with self.assertRaises(RuntimeError):
                self.desktop.press_key("ctrl+c")
        self.assertEqual(key.call_args_list,
                         [mock.call(KEYS["ctrl"], True), mock.call(ord("c"), True),
                          mock.call(KEYS["ctrl"], False)])

    def test_unknown_key_presses_nothing(self):
        with self.assertRaises(DesktopError):
            self.desktop.press_key("ctrl+nope")
        self.notify.assert_not_called()


class NoSessionTests(unittest.TestCase):
    def test_every_action_needs_a_session(self):
        desktop = idle_desktop()
        actions = {
            "list_windows": (), "screenshot": (), "open_app": ("calculator",),
            "list_elements": ("calc",), "press": (0,), "set_text": (0, "x"),
            "click": (1, 1), "move": (1, 1), "drag": (1, 1, 2, 2),
            "scroll": (1, 1, "up"), "type_text": ("a",), "press_key": ("a",),
        }
        for name, args in actions.items():
            with self.subTest(action=name):
                with self.assertRaisesRegex(DesktopError, "No active desktop session"):
                    getattr(desktop, name)(*args)


if __name__ == "__main__":
    unittest.main()
