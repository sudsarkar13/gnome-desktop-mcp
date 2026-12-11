import unittest
from unittest import mock

import server
from server import DesktopError, KEYS

from .helpers import active_desktop, idle_desktop, quiet_time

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
        mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        self.shell_calls.append((method, args))
        return self.user_pointer if method == "Pointer" else None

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
        self.assertEqual(self.shell_calls, [])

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
        with mock.patch.object(self.desktop, "_require", side_effect=[None, DesktopError("ended")]):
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
