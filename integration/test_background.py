import time

from support import (
    KEYBOARD, DesktopTestCase, ToolError, alt_tab, evaluate, extension, find_window, in_front,
    press_escape, use_window, wait_for)

GREEN, BLUE, RED = "#00ff00", "#0000ff", "#ff0000"


def place(title):
    return evaluate(f"(({{x, y, width, height}}) => [x, y, width, height])"
                    f"({find_window(title)}.get_frame_rect())")


class BackgroundTestCase(DesktopTestCase):
    """The user works in a blue window that covers the green one Claude uses."""

    def setUp(self):
        super().setUp()
        _, self.app = self.window("test.green", "Green", 700, 500, GREEN)
        self.window("claude.test", "Claude", 600, 400, RED)
        _, self.user = self.window("test.blue", "Blue", 1000, 700, BLUE)
        use_window("Blue")
        self.start("test.green")


class WorkingBehindTests(BackgroundTestCase):
    def tearDown(self):
        self.assertEqual(in_front(), "Blue")
        self.assertEqual(self.user(), [])

    def test_controls_work_without_bringing_the_app_forward(self):
        before = place("Claude")
        self.server("press", element=self.server.element("Green", "Go"))
        self.server("set_text", element=self.server.element("Green", ""), text="hello")
        wait_for(lambda: self.app() == ["pressed", "text hello"])
        self.assertEqual(place("Claude"), before)

    def test_a_covered_window_can_be_seen_and_stays_up_to_date(self):
        window = self.server.windows()["test.green"]
        before = self.server("screenshot", window=window)
        self.assertTrue(before.find(GREEN))
        self.server("set_text", element=self.server.element("Green", ""), text="hello")
        self.assertNotEqual(self.server("screenshot", window=window).data, before.data)

    def test_minimized_and_faraway_windows_work_too(self):
        window = self.server.windows()["test.green"]
        for away in ("minimize()", "change_workspace_by_index(1, true)"):
            with self.subTest(away=away):
                evaluate(f"{find_window('Green')}.{away}; 0")
                time.sleep(0.5)
                use_window("Blue")
                self.assertTrue(self.server("screenshot", window=window).find(GREEN))
                self.server("press", element=self.server.element("Green", "Go"))
                evaluate(f"{find_window('Green')}.unminimize(); 0")
                use_window("Blue")
        wait_for(lambda: self.app() == ["pressed"] * 2)

    def test_new_windows_stay_behind(self):
        self.server("press", element=self.server.element("Green", "Open another"))
        wait_for(lambda: evaluate(f"!!{find_window('Green 2')}"))
        time.sleep(1)
        self.assertEqual(in_front(), "Blue")
        self.server("open_application", app="Calculator")
        wait_for(lambda: evaluate(f"!!{find_window('Calculator')}"))
        time.sleep(1)

    def test_the_app_cannot_push_itself_forward(self):
        come_forward = f"{find_window('Green')}.activate(global.get_current_time()); 0"
        self.server("press", element=self.server.element("Green", "Go"))
        for _ in range(3):
            evaluate(come_forward)
            time.sleep(0.2)
            self.assertEqual(in_front(), "Blue")

    def test_the_user_can_always_switch(self):
        self.server("press", element=self.server.element("Green", "Go"))
        use_window("Green")
        self.assertEqual(in_front(), "Green")
        use_window("Blue")

    def test_the_user_can_switch_with_alt_tab(self):
        use_window("Green")
        use_window("Blue")
        self.server("press", element=self.server.element("Green", "Go"))
        alt_tab()
        wait_for(lambda: in_front() == "Green")
        time.sleep(0.5)
        self.assertEqual(in_front(), "Green")
        use_window("Blue")
        self.assertEqual(self.user(), ["key Alt_L"])
        self.user = list  # that key was the user's own

    def test_the_keyboard_goes_back_to_the_window_the_user_is_in_now(self):
        self.window("test.white", "White", 600, 400, "#ffffff")
        self.server("press", element=self.server.element("Green", "Go"))
        use_window("White")
        evaluate(f"{find_window('Green')}.activate(global.get_current_time()); 0")
        time.sleep(0.5)
        self.assertEqual(in_front(), "White")
        use_window("Blue")

    def test_nothing_is_drawn_or_recorded_while_waiting(self):
        self.server("press", element=self.server.element("Green", "Go"))
        self.assertFalse(extension("it._cursor.visible"))
        self.assertEqual(extension("it._copy.opacity"), 0)
        time.sleep(1)
        evaluate("globalThis.frames = 0; globalThis.counting = "
                 "global.stage.connect('after-paint', () => globalThis.frames++); 0")
        time.sleep(3)
        frames = evaluate("global.stage.disconnect(globalThis.counting); globalThis.frames")
        self.assertLess(frames, 10)


class TakingOverTests(BackgroundTestCase):
    QUESTION = "Claude wants full control of your screen"

    def click_go(self):
        window = self.server.windows()["test.green"]
        width, _ = self.server("screenshot", window=window).size
        self.click(width // 2, 150)

    def layout(self):
        """Every window with its place, bottom to top, and the one with the keyboard."""
        return evaluate("""global.get_window_actors().map(({meta_window: w}) => {
            const {x, y, width, height} = w.get_frame_rect();
            return [w.title, w.minimized, x, y, width, height];
        })"""), in_front()

    def test_everything_makes_room_and_comes_back(self):
        self.window("test.grey", "Minimized")
        evaluate(f"{find_window('Minimized')}.minimize(); 0")
        self.window("test.pink", "Pink")
        use_window("Blue")
        before = self.layout()
        self.click_go()
        wait_for(lambda: self.app() == ["pressed"])
        self.assertEqual(in_front(), "Green")
        away = {title: minimized for title, minimized, *_ in self.layout()[0]}
        self.assertEqual(away, {"Green": False, "Claude": False, "Blue": True, "Pink": True, "Minimized": True})
        self.assertNotEqual(place("Claude"), [row[2:] for row in before[0] if row[0] == "Claude"][0])
        self.server("stop_session")
        time.sleep(1.5)
        self.assertEqual(self.layout(), before)
        self.assertEqual(len([q for q in self.questions() if q.startswith(self.QUESTION)]), 1)

    def test_large_windows_come_back_too(self):
        for title, change in (("Claude", "maximize"), ("Blue", "maximize"), ("Claude", "make_fullscreen")):
            with self.subTest(title=title, change=change):
                evaluate(f"{find_window(title)}.{change}(); 0")
                time.sleep(0.8)
                use_window("Blue")
                time.sleep(0.8)
                before = self.layout()
                self.start("test.green")
                self.click_go()
                self.server("stop_session")
                time.sleep(1.5)
                self.assertEqual(self.layout(), before)

    def test_the_mouse_can_be_settled(self):
        self.server("set_permission", what="mouse", answer="always")
        self.click_go()
        self.server("stop_session")
        self.assertFalse([q for q in self.questions() if q.startswith(self.QUESTION)])
        self.server("set_permission", what="mouse", answer="never")
        self.start("test.green")
        with self.assertRaisesRegex(ToolError, "does not want their mouse"):
            self.click_go()

    def test_nothing_is_taken_without_asking(self):
        before = self.layout()
        self.server("screenshot", window=self.server.windows()["test.green"])
        with self.assertRaisesRegex(ToolError, "Call request_full_control"):
            self.server("left_click", coordinate=[350, 150])
        self.server("request_full_control", reason="To test.")
        time.sleep(1)
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.app(), [])

    def test_a_refusal_leaves_everything_alone(self):
        self.server("list_elements", app="Green")
        before = self.layout()
        self.answer("Don't allow")
        for _ in range(2):
            with self.assertRaisesRegex(ToolError, "does not want their mouse"):
                self.click_go()
        self.assertEqual(self.layout(), before)
        self.server("press", element=self.server.element("Green", "Go"))
        wait_for(lambda: self.app() == ["pressed"])
        self.assertEqual(len(self.questions()), 2)

    def test_escape_stops_it(self):
        before = self.layout()
        self.click_go()
        press_escape()
        time.sleep(1.5)
        self.assertEqual(self.layout(), before)
        with self.assertRaisesRegex(ToolError, "may have stopped sharing"):
            self.click(5, 5)
        # and it belongs to the apps again
        press_escape()
        wait_for(lambda: "key Escape" in self.user())

    def test_escape_does_nothing_special_in_the_background(self):
        self.server("list_elements", app="Green")
        press_escape()
        wait_for(lambda: "key Escape" in self.user())
        self.server("list_windows")

    def test_the_apps_own_escape_reaches_it(self):
        self.click_go()
        self.server("key", text="Escape")
        wait_for(lambda: "key Escape" in self.app())
        self.server("list_windows")
        press_escape()
        time.sleep(1)
        with self.assertRaisesRegex(ToolError, "may have stopped sharing"):
            self.server("list_windows")

    def test_a_click_waits_for_the_user(self):
        window = self.server.windows()["test.green"]
        self.server("screenshot", window=window)
        self.server("request_full_control", reason="To test.")
        self.addCleanup(evaluate, "GLib.source_remove(globalThis.typing); 0")
        evaluate(KEYBOARD + """
            globalThis.typing = GLib.timeout_add(0, 300, () => {
                tap(Clutter.KEY_Shift_L);
                return true;
            }); 0""")
        time.sleep(1)
        self.server.send("left_click", coordinate=[350, 150])
        with self.assertRaises(TimeoutError):
            self.server.receive(4)
        self.assertEqual(in_front(), "Blue")
        with self.assertRaisesRegex(ToolError, "busy"):
            self.server.receive(40)
        self.assertEqual(self.app(), [])
