import time

from support import (
    DesktopTestCase, ToolError, evaluate, extension, find_window, in_front, use_window, wait_for)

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
        self.server("start_session")

    def card(self):
        return extension("it._card.visible")


class WorkingBehindTests(BackgroundTestCase):
    def tearDown(self):
        self.assertEqual(in_front(), "Blue")
        self.assertEqual(self.user(), [])
        super().tearDown()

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
        self.server("open_app", name="Calculator")
        wait_for(lambda: evaluate(f"!!{find_window('Calculator')}"))
        time.sleep(1)

    def test_the_card_shows_the_app(self):
        self.assertFalse(self.card())
        self.server("press", element=self.server.element("Green", "Go"))
        self.assertTrue(self.card())
        x, y, width, height = extension("[it._card.x, it._card.y, it._card.width, it._card.height]")
        self.assertLess(x + width, 400)
        self.assertLessEqual(y + height, 800)
        self.assertGreater(y, 400)
        # the cursor points at the middle of the button
        cursor = extension("[it._cardCursor.x / it._cardStage.width,"
                           " it._cardCursor.y / it._cardStage.height]")
        self.assertAlmostEqual(cursor[0], 0.5, delta=0.05)
        self.assertAlmostEqual(cursor[1], 0.5, delta=0.12)

        use_window("Green")
        self.assertFalse(self.card())
        use_window("Blue")
        self.assertTrue(self.card())
        self.server("stop_session")
        self.assertFalse(self.card())


class TakingOverTests(BackgroundTestCase):
    def click(self):
        window = self.server.windows()["test.green"]
        width, height = self.server("screenshot", window=window).size
        self.server("click", x=width // 2, y=height // 2)

    def test_a_click_brings_the_app_forward(self):
        before = place("Claude")
        self.click()
        wait_for(lambda: self.app() == ["pressed"])
        self.assertEqual(in_front(), "Green")
        self.assertFalse(self.card())
        self.assertNotEqual(place("Claude"), before)
        self.server("stop_session")
        wait_for(lambda: place("Claude") == before)

    def test_a_click_waits_for_the_user(self):
        self.addCleanup(evaluate, "GLib.source_remove(globalThis.typing); 0")
        evaluate("""
            const {Clutter} = imports.gi;
            const keyboard = Clutter.get_default_backend().get_default_seat()
                .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
            globalThis.typing = GLib.timeout_add(0, 300, () => {
                keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter.KEY_Shift_L, 1);
                keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter.KEY_Shift_L, 0);
                return true;
            }); 0""")
        window = self.server.windows()["test.green"]
        self.server("screenshot", window=window)
        self.server.send("click", x=350, y=250)
        with self.assertRaises(TimeoutError):
            self.server.receive(4)
        self.assertEqual(in_front(), "Blue")
        with self.assertRaisesRegex(ToolError, "busy"):
            self.server.receive(40)
        self.assertEqual(self.app(), [])
