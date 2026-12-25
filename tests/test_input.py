import json
import time
import unittest
from unittest import mock

import server
from server import DesktopError, KEYS

from .helpers import active_desktop, idle_desktop, monitor, open_window, quiet_time

MOTION = "NotifyPointerMotionAbsolute"
BACK = "NotifyPointerMotion"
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
        self.idle = mock.patch.object(server, "idle_time", return_value=60).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        self.shell_calls.append((method, args))
        if method == "Pointer":
            moved = [call.args[3:] for call in self.notify.call_args_list if call.args[0] == MOTION]
            return moved[-1] if moved and self.user_pointer else self.user_pointer
        if method == "Windows":
            return (json.dumps(self.windows),)
        if method in ("At", "Focus"):
            app = self.under_pointer if method == "At" else self.with_keyboard
            return (json.dumps({"id": 1, "app": app, "name": app}),)
        if method == "Raise" and args[0] == 1:
            self.under_pointer = "calc"
        return None

    def left_click(self, x, y):
        self.desktop.click("left", 1, [x, y])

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


class MonitorTests(InputTestCase):
    def setUp(self):
        super().setUp()
        self.desktop.screens = [monitor(42), monitor(43, x=1366, y=100)]

    def test_each_monitor_counts_from_its_own_corner(self):
        self.desktop._warp(1366, 100)
        self.desktop._warp(1365, 100)
        self.assertEqual(self.sent(MOTION), [(43, 0, 0), (42, 1365, 100)])

    def test_a_monitor_that_is_not_shared_is_out_of_reach(self):
        with self.assertRaisesRegex(DesktopError, "does not share"):
            self.desktop._warp(1400, 50)
        self.assertEqual(self.sent(MOTION), [])


class ClickTests(InputTestCase):
    def test_click_moves_and_presses(self):
        self.left_click(100, 50)
        self.assertEqual(self.sent(MOTION), [(42, 200, 100)] * 2)
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])
        self.assertIn(("Point", (0, 200, 100, False)), self.shell_calls)

    def stop_after_a_click(self, idle):
        self.left_click(100, 50)
        self.assertEqual(self.sent(BACK), [])
        self.desktop.last_input = time.monotonic() - 5
        self.idle.return_value = idle
        with mock.patch.object(self.desktop, "_call"):
            self.desktop.stop()
        return self.sent(BACK)

    def test_the_pointer_goes_back_at_the_end(self):
        self.assertEqual(self.stop_after_a_click(idle=5), [(-190, -80)])

    def test_the_pointer_stays_if_the_user_has_moved_it(self):
        self.assertEqual(self.stop_after_a_click(idle=1), [])

    def test_the_pointer_stays_if_its_position_is_unknown(self):
        self.user_pointer = None
        self.assertEqual(self.stop_after_a_click(idle=5), [])

    def test_right_button(self):
        self.desktop.click("right", 1, [1, 1])
        self.assertEqual(self.sent(BUTTON), [(RIGHT, 1), (RIGHT, 0)])

    def test_several_clicks(self):
        self.desktop.click("left", 3, [1, 1])
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)] * 3)

    def test_without_a_point_it_clicks_where_the_pointer_is(self):
        self.desktop.click("left", 1)
        self.assertEqual(self.sent(MOTION), [(42, 10, 20)] * 2)
        self.notify.reset_mock()
        self.user_pointer = (1200.0, 20.0)
        with self.assertRaisesRegex(DesktopError, "outside the latest screenshot"):
            self.desktop.click("left", 1)

    def test_modifiers_are_held_during_the_click(self):
        self.desktop.click("left", 1, [1, 1], "ctrl+shift")
        order = [call.args[2:] for call in self.notify.call_args_list if call.args[0] in (KEY, BUTTON)]
        ctrl, shift = KEYS["ctrl"], KEYS["shift"]
        self.assertEqual(order, [(ctrl, 1), (shift, 1), (LEFT, 1), (LEFT, 0), (shift, 0), (ctrl, 0)])

    def test_other_keys_are_not_held(self):
        for keys in ("super", "a", "ctrl+t"):
            with self.subTest(keys=keys):
                with self.assertRaisesRegex(DesktopError, "Only shift, ctrl and alt"):
                    self.desktop.click("left", 1, [1, 1], keys)
        self.notify.assert_not_called()

    def test_the_pointer_in_screenshot_pixels(self):
        self.assertEqual(self.desktop.cursor_position(), "X=5,Y=10")

    def test_click_outside_the_screenshot_does_nothing(self):
        with self.assertRaises(DesktopError):
            self.left_click(900, 900)
        self.notify.assert_not_called()

    def test_click_needs_a_session(self):
        self.desktop.session = None
        with self.assertRaisesRegex(DesktopError, "No active desktop session"):
            self.left_click(1, 1)
        self.notify.assert_not_called()

    def test_move_does_not_click(self):
        self.desktop.mouse_move([100, 50])
        self.assertEqual(self.sent(MOTION), [(42, 200, 100)] * 2)
        self.assertEqual(self.sent(BUTTON), [])
        self.assertEqual(self.sent(BACK), [])


class GuardTests(InputTestCase):
    """The real mouse and keyboard only ever reach apps the user allowed."""

    def test_an_app_covered_by_something_private_is_brought_forward(self):
        for cover in ("claude-desktop", "bank"):
            with self.subTest(cover=cover):
                self.under_pointer = cover
                self.left_click(100, 50)
                self.assertIn(("Raise", (1,)), self.shell_calls)
                self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])
                self.notify.reset_mock()

    def refused(self):
        with self.assertRaisesRegex(DesktopError, "no app the user allowed"):
            self.left_click(100, 50)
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
        self.windows = [open_window(1, width=1000, height=500), open_window(2)]
        self.desktop.view_window = 1
        self.left_click(100, 50)
        self.assertIn(("Raise", (1,)), self.shell_calls)

    def test_something_opening_under_the_pointer_stops_the_click(self):
        calc = {"id": 1, "app": "calc", "name": "Calc"}
        with mock.patch.object(self.desktop, "_hit", side_effect=[calc, None, None]):
            self.refused()

    def test_another_window_of_an_allowed_app_is_not_clicked_instead(self):
        self.windows = [open_window(1), open_window(2)]
        self.desktop.view_window = 2
        self.refused()
        self.assertIn(("Raise", (2,)), self.shell_calls)

    def test_a_window_that_moved_is_still_hit(self):
        self.windows = [open_window(x=300, y=40)]
        self.desktop.view_window = 1
        self.left_click(100, 50)
        self.assertEqual(self.sent(MOTION)[0], (42, 500, 140))

    def test_a_window_that_was_resized_or_closed_needs_a_new_screenshot(self):
        self.desktop.view_window = 1
        for left in ([open_window(width=700)], []):
            with self.subTest(left=left):
                self.windows = left
                with self.assertRaisesRegex(DesktopError, "Take a new screenshot"):
                    self.left_click(100, 50)
        self.assertEqual(self.sent(BUTTON), [])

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
        with mock.patch.object(self.desktop, "_check_focus", side_effect=[None] * 3 + [DesktopError("moved")]):
            with self.assertRaises(DesktopError):
                self.desktop.type_text("abc")
        self.assertEqual(self.sent(KEY), [(ord("a"), 1), (ord("a"), 0)])

    def test_no_typing_where_commands_run(self):
        with mock.patch.object(server, "runs_commands", return_value=True):
            with self.assertRaisesRegex(DesktopError, "can run commands"):
                self.desktop.type_text("ls")
            self.left_click(100, 50)
            self.notify.reset_mock()
            for act in (lambda: self.desktop.click("right", 1, [1, 1]), lambda: self.desktop.click("middle", 1, [1, 1]),
                        lambda: self.desktop.click("left", 1, [1, 1], "shift"),
                        lambda: self.desktop.drag([1, 1], [9, 9]), self.desktop.hold_button):
                with self.assertRaisesRegex(DesktopError, "Only plain left clicks"):
                    act()
        self.assertEqual(self.sent(KEY) + self.sent(BUTTON), [])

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


class TakeOverTests(InputTestCase):
    """The real mouse and keyboard are only used once the user leaves them alone."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0
        clock = mock.patch.object(server, "time").start()
        clock.monotonic.side_effect = lambda: self.now
        clock.sleep.side_effect = self.sleep

    def sleep(self, seconds):
        self.now += seconds

    def test_the_chat_window_makes_room_once(self):
        self.left_click(100, 50)
        self.desktop.type_text("a")
        self.assertEqual(self.shell_calls.count(("TakeOver", ())), 1)

    def test_nothing_is_taken_over_without_full_control(self):
        self.desktop.may_take_over = None
        with mock.patch.object(server, "ask") as ask:
            for act in (lambda: self.left_click(100, 50), lambda: self.desktop.type_text("a"),
                        lambda: self.desktop.mouse_move([1, 1]), lambda: self.desktop.scroll("down", 1, [1, 1])):
                with self.assertRaisesRegex(DesktopError, "Call request_full_control"):
                    act()
        ask.assert_not_called()
        self.notify.assert_not_called()
        self.assertNotIn(("TakeOver", ()), self.shell_calls)

    def test_the_user_is_asked_once(self):
        self.desktop.may_take_over = None
        with mock.patch.object(server, "ask", return_value=True) as ask:
            self.desktop.request_full_control("To draw a circle.")
            self.desktop.request_full_control("To draw a circle.")
        ask.assert_called_once()
        self.assertIn("To draw a circle.", ask.call_args.args[1])
        self.assertNotIn(("TakeOver", ()), self.shell_calls)
        self.left_click(100, 50)
        self.assertIn(("TakeOver", ()), self.shell_calls)

    def test_a_refusal_sticks_and_nothing_happens(self):
        self.desktop.may_take_over = None
        with mock.patch.object(server, "ask", return_value=False) as ask:
            for _ in range(2):
                with self.assertRaisesRegex(DesktopError, "does not want"):
                    self.desktop.request_full_control("")
        ask.assert_called_once()
        self.notify.assert_not_called()
        self.assertNotIn(("TakeOver", ()), self.shell_calls)

    def test_no_answer_can_be_asked_again(self):
        self.desktop.may_take_over = None
        with mock.patch.object(server, "ask", return_value=None) as ask:
            for _ in range(2):
                with self.assertRaisesRegex(DesktopError, "has not answered"):
                    self.desktop.request_full_control("")
        self.assertEqual(ask.call_count, 2)

    def test_stopping_takes_the_permission_back(self):
        self.desktop._closed()
        self.assertIsNone(self.desktop.may_take_over)

    def test_waits_while_the_user_is_busy(self):
        self.idle.side_effect = [0.1, 0.0, 0.3, 1.5]
        self.left_click(100, 50)
        self.assertEqual(self.idle.call_count, 4)
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])

    def test_gives_up_when_the_user_stays_busy(self):
        self.idle.return_value = 0.1
        with self.assertRaisesRegex(DesktopError, "busy"):
            self.left_click(100, 50)
        self.assertEqual(self.sent(BUTTON), [])
        self.assertNotIn(("TakeOver", ()), self.shell_calls)
        self.assertGreater(self.now, 1000 + server.USER_WAIT)

    def test_its_own_input_is_not_mistaken_for_the_user(self):
        self.desktop.last_input = self.now - 0.3
        self.idle.return_value = 0.3
        self.left_click(100, 50)
        self.idle.assert_called_once()

    def test_a_session_stopped_while_waiting_ends_the_wait(self):
        def stop():
            self.desktop.session = None
            return 0.1

        self.idle.side_effect = stop
        with self.assertRaisesRegex(DesktopError, "No active desktop session"):
            self.left_click(100, 50)
        self.idle.assert_called_once()


class DragTests(InputTestCase):
    def test_drag_holds_the_button_from_start_to_end(self):
        self.desktop.drag([0, 0], [100, 50])
        calls = [(call.args[0], call.args[2:]) for call in self.notify.call_args_list]
        pressed = calls.index((BUTTON, (LEFT, 1)))
        released = calls.index((BUTTON, (LEFT, 0)))
        self.assertLess(pressed, released)
        steps = [args for method, args in calls[pressed:released] if method == MOTION]
        self.assertEqual(len(steps), 10)
        self.assertEqual(steps[-1], (42, 200, 100))

    def test_bad_target_is_refused_before_anything_happens(self):
        with self.assertRaises(DesktopError):
            self.desktop.drag([0, 0], [9999, 0])
        self.notify.assert_not_called()

    def test_button_is_released_when_the_drag_fails(self):
        # the first two moves belong to arriving at the start point
        with mock.patch.object(self.desktop, "_move", side_effect=[None, None, DesktopError("lost")]):
            with self.assertRaises(DesktopError):
                self.desktop.drag([0, 0], [100, 50])
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])


class HeldButtonTests(InputTestCase):
    def test_it_stays_down_until_released(self):
        self.desktop.hold_button()
        self.desktop.mouse_move([100, 50])
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1)])
        with self.assertRaisesRegex(DesktopError, "already held"):
            self.desktop.hold_button()
        self.desktop.release_button()
        self.desktop.release_button()
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])

    def test_it_is_not_carried_over_other_apps(self):
        self.desktop.hold_button()
        self.under_pointer, self.windows = "bank", [open_window(2, "bank")]
        with self.assertRaisesRegex(DesktopError, "no app the user allowed"):
            self.desktop.mouse_move([100, 50])
        self.assertEqual(self.sent(MOTION), [])

    def test_stopping_releases_it(self):
        self.desktop.hold_button()
        with mock.patch.object(self.desktop, "_call"):
            self.desktop.stop()
        self.assertEqual(self.sent(BUTTON), [(LEFT, 1), (LEFT, 0)])
        self.assertFalse(self.desktop.button_held)


class ScrollTests(InputTestCase):
    def test_directions_use_the_right_axis_and_sign(self):
        for direction, step in (("up", (0, -1)), ("down", (0, 1)),
                                ("left", (1, -1)), ("right", (1, 1))):
            with self.subTest(direction=direction):
                self.notify.reset_mock()
                self.desktop.scroll(direction, 2, [1, 1])
                self.assertEqual(self.sent(AXIS), [step, step])

    def test_amounts_out_of_range_are_refused(self):
        for amount in (0, 101):
            with self.subTest(amount=amount):
                with self.assertRaisesRegex(DesktopError, "scroll_amount must be from 1 to 100"):
                    self.desktop.scroll("down", amount, [1, 1])
        self.notify.assert_not_called()

    def test_unknown_direction_is_refused(self):
        with self.assertRaisesRegex(DesktopError, "Unknown direction"):
            self.desktop.scroll("sideways", 1, [1, 1])
        self.notify.assert_not_called()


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
        self.desktop.taken_over = True
        with mock.patch.object(self.desktop, "_require", side_effect=[None] * 3 + [DesktopError("ended")]):
            with self.assertRaises(DesktopError):
                self.desktop.type_text("abc")
        self.assertEqual(self.sent(KEY), [(ord("a"), 1), (ord("a"), 0)])

    def test_shortcut_presses_in_order_and_releases_in_reverse(self):
        self.desktop.press_key("ctrl+shift+t")
        ctrl, shift, t = KEYS["ctrl"], KEYS["shift"], ord("t")
        self.assertEqual(self.sent(KEY), [(ctrl, 1), (shift, 1), (t, 1),
                                          (t, 0), (shift, 0), (ctrl, 0)])

    def test_its_own_escape_does_not_stop_the_session(self):
        self.desktop.press_key("Escape")
        self.desktop.press_key("a")
        switched = [args for name, args in self.shell_calls if name == "EscapeStops"]
        self.assertEqual(switched, [(False,), (True,)])

    def test_held_keys_are_released_if_a_press_fails(self):
        with mock.patch.object(self.desktop, "_key", side_effect=[None, RuntimeError("boom"), None]) as key:
            with self.assertRaises(RuntimeError):
                self.desktop.press_key("ctrl+c")
        self.assertEqual(key.call_args_list,
                         [mock.call(KEYS["ctrl"], True), mock.call(ord("c"), True),
                          mock.call(KEYS["ctrl"], False)])

    def test_a_key_can_be_repeated(self):
        self.desktop.press_key("Tab", repeat=3)
        self.assertEqual(self.sent(KEY), [(KEYS["tab"], 1), (KEYS["tab"], 0)] * 3)
        for repeat in (0, 101):
            with self.assertRaisesRegex(DesktopError, "repeat must be from 1 to 100"):
                self.desktop.press_key("Tab", repeat=repeat)

    def test_a_key_can_be_held(self):
        with mock.patch.object(self.desktop, "_pause") as pause:
            self.desktop.hold_key("shift+Down", 2)
        pause.assert_called_once_with(2)
        shift, down = KEYS["shift"], KEYS["down"]
        self.assertEqual(self.sent(KEY), [(shift, 1), (down, 1), (down, 0), (shift, 0)])

    def test_escape_is_not_held(self):
        with self.assertRaisesRegex(DesktopError, "stops you with it"):
            self.desktop.hold_key("Escape", 2)
        with self.assertRaisesRegex(DesktopError, "duration must be"):
            self.desktop.hold_key("a", 101)
        self.notify.assert_not_called()

    def test_unknown_key_presses_nothing(self):
        with self.assertRaises(DesktopError):
            self.desktop.press_key("ctrl+nope")
        self.notify.assert_not_called()


class WaitTests(unittest.TestCase):
    def test_waiting_ends_with_the_session(self):
        desktop = active_desktop()
        started = time.monotonic()
        desktop.wait(0.3)
        self.assertGreaterEqual(time.monotonic() - started, 0.3)
        with mock.patch.object(desktop, "_require", side_effect=DesktopError("ended")):
            with self.assertRaisesRegex(DesktopError, "ended"):
                desktop.wait(100)
        with self.assertRaisesRegex(DesktopError, "duration must be from 0 to 100"):
            desktop.wait(101)


class NoSessionTests(unittest.TestCase):
    def test_every_action_needs_a_session(self):
        desktop = idle_desktop()
        actions = {
            "request_full_control": ("",), "list_windows": (), "screenshot": (), "zoom": ([0, 0, 1, 1],),
            "open_app": ("calculator",), "list_elements": ("calc",), "press": (0,), "set_text": (0, "x"),
            "click": ("left", 1, [1, 1]), "mouse_move": ([1, 1],), "drag": ([1, 1], [2, 2]),
            "hold_button": (), "release_button": (), "cursor_position": (), "scroll": ("up", 1, [1, 1]),
            "type_text": ("a",), "press_key": ("a",), "hold_key": ("a", 1), "wait": (1,),
        }
        for name, args in actions.items():
            with self.subTest(action=name):
                with self.assertRaisesRegex(DesktopError, "No active desktop session"):
                    getattr(desktop, name)(*args)


if __name__ == "__main__":
    unittest.main()
