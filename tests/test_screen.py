import base64
import contextlib
import json
import os
import tempfile
import unittest
from unittest import mock

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gst", "1.0")
from gi.repository import GdkPixbuf, Gst

import server
from server import DesktopError

from .helpers import active_desktop, monitor, open_window, quiet_time


def make_frame(width, height, fill=0):
    buffer = Gst.Buffer.new_wrapped(bytes([fill]) * (width * height * 4))
    caps = Gst.Caps.from_string(
        f"video/x-raw,format=RGBx,width={width},height={height},framerate=0/1")
    return Gst.Sample.new(buffer, caps, None, None)


def stream(desktop, frame):
    """Make the screen recording deliver this frame, or None."""
    pipeline = mock.Mock()
    pipeline.get_by_name.return_value.emit.return_value = frame
    desktop._open_stream = mock.Mock(return_value=pipeline)
    return pipeline


def load(data):
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    return loader.get_pixbuf()


def picture_size(data):
    image = load(data)
    return image.get_width(), image.get_height()


def pixel(data, x, y):
    image = load(data)
    start = y * image.get_rowstride() + x * image.get_n_channels()
    return tuple(image.get_pixels()[start:start + 3])


WHITE = (255, 255, 255)
HIDDEN = (0x20, 0x20, 0x20)


def save_picture(width, height, fill):
    """A PNG file like the one the extension writes for a window."""
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
    image.fill(fill)
    handle, path = tempfile.mkstemp(suffix=".png")
    os.close(handle)
    image.savev(path, "png", [], [])
    return path


class ListWindowsTests(unittest.TestCase):
    def test_claude_and_system_windows_are_left_out(self):
        listing = [
            open_window(1, "calc", "Calculator", width=300, height=400),
            open_window(2, "Claude", "Claude", width=440, height=500),
            open_window(3, "gnome-shell", "Screen Sharing", width=200, height=100),
            open_window(4, "bank", "My balance", width=50, height=50),
        ]
        with mock.patch.object(server, "windows", return_value=listing):
            text = active_desktop().list_windows()
        self.assertEqual(text.splitlines(), ["1 Calc: 'Calculator' 300x400",
                                             "4 Bank: (the user has not been asked yet) 50x50"])


@unittest.skipUnless(Gst.ElementFactory.find("pngenc"), "needs the GStreamer png encoder")
class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        # a 2x screen: 1366x768 logical pixels, 2732x1536 in the frame
        stream(self.desktop, make_frame(2732, 1536))
        self.masked = []
        self.captured = []
        self.shell = mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        self.windows = mock.patch.object(server, "windows", return_value=[
            open_window(7, x=100, y=50, width=400, height=300),
            open_window(8, width=1000, height=600),
            open_window(9, "Claude", x=1000, width=366, height=400),
        ]).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        if method == "Masked":
            return (json.dumps(self.masked),)
        if method == "Capture":
            # a 2x screen again: the window is drawn at twice its size
            size = {7: (800, 600), 8: (2000, 1200)}[args[0]]
            self.captured.append(save_picture(*size, 0xFFFFFFFF))
            return (self.captured[-1],)
        return None

    def asked_for(self, method):
        return [call for call in self.shell.call_args_list if call.args[0] == method]

    def test_whole_screen_is_scaled_down_to_the_size_limit(self):
        data, size = self.desktop.screenshot()
        self.assertEqual(size, (1366, 768))
        self.assertEqual(picture_size(data), (1366, 768))
        self.assertEqual(self.desktop.view, (0, 0, 1366, 768, 1366, 768))

    def test_window_is_captured_on_its_own(self):
        data, size = self.desktop.screenshot(window=7)
        self.assertEqual(size, (800, 600))
        self.assertEqual(picture_size(data), (800, 600))
        self.assertEqual(self.desktop.view, (100, 50, 400, 300, 800, 600))
        self.assertEqual(self.asked_for("Watch"), [mock.call("Watch", "(u)", 7)])
        self.assertEqual(self.asked_for("Raise"), [])
        self.assertEqual(self.asked_for("Capture"), [mock.call("Capture", "(u)", 7)])

    def test_a_window_picture_is_never_blanked_or_taken_from_the_screen(self):
        self.masked = [[100, 50, 400, 300]]  # Claude covering the whole window
        data, _ = self.desktop.screenshot(window=7)
        self.assertEqual(pixel(data, 400, 300), WHITE)
        self.assertEqual(self.asked_for("Masked"), [])

    def test_the_picture_file_is_deleted_after_reading(self):
        self.desktop.screenshot(window=7)
        self.assertFalse(os.path.exists(self.captured[0]))

    def test_window_that_cannot_be_captured(self):
        for reply in (None, ("",)):
            with mock.patch.object(server, "shell", return_value=reply):
                with self.assertRaisesRegex(DesktopError, "Could not capture"):
                    self.desktop.screenshot(window=7)

    def test_a_large_window_is_scaled_down_too(self):
        _, size = self.desktop.screenshot(window=8)
        self.assertEqual(size, (1366, 820))
        self.assertEqual(self.desktop.view, (0, 0, 1000, 600, 1366, 820))

    def test_clicks_after_a_window_screenshot_land_inside_that_window(self):
        self.desktop.screenshot(window=7)
        self.assertEqual(self.desktop._point(400, 300), (300, 200))

    def test_unknown_window(self):
        with self.assertRaisesRegex(DesktopError, "No window with id 99"):
            self.desktop.screenshot(window=99)
        self.assertEqual(self.asked_for("Raise"), [])

    def test_claudes_own_window_cannot_be_captured(self):
        with self.assertRaisesRegex(DesktopError, "No window with id 9"):
            self.desktop.screenshot(window=9)
        self.assertEqual(self.asked_for("Raise"), [])

    def test_no_picture_yet(self):
        stream(self.desktop, None)
        with self.assertRaisesRegex(DesktopError, "No picture received"):
            self.desktop.screenshot()

    def test_the_screen_is_only_recorded_for_the_moment_of_a_picture(self):
        for frame in (make_frame(1366, 768), None):
            pipeline = stream(self.desktop, frame)
            with contextlib.suppress(DesktopError):
                self.desktop.screenshot()
            pipeline.set_state.assert_called_once_with(Gst.State.NULL)

    def test_the_card_gets_a_small_copy_once(self):
        self.assertEqual(self.desktop.preview(), {"active": True, "name": None, "cursor": None, "picture": 0})
        self.desktop.screenshot(window=7)
        card = self.desktop.preview()
        self.assertEqual((card["name"], card["picture"]), ("Calc", 1))
        self.assertEqual(picture_size(base64.b64decode(card["image"].split(",")[1])), (640, 480))
        self.assertNotIn("image", self.desktop.preview(seen=1))

    def test_see_through_corners_do_not_stop_the_card(self):
        image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 100, 50)
        image.fill(0x00000000)
        self.desktop._show_in_card(image, (0, 0, 100, 50), "Calc")
        data = base64.b64decode(self.desktop.preview()["image"].split(",")[1])
        self.assertEqual(picture_size(data), (100, 50))

    def test_the_card_shows_where_the_cursor_is(self):
        self.desktop.screenshot(window=7)
        self.desktop._point_in_card(300, 125)
        self.assertEqual(self.desktop.preview()["cursor"], [0.5, 0.25])


class ZoomTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        # a screenshot of 1000x500, scaled down from a picture twice that size
        self.desktop.view = (0, 0, 1000, 500, 1000, 500)
        self.desktop.picture = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 2000, 1000)
        self.desktop.picture.fill(0xFFFFFFFF)
        self.desktop.picture.new_subpixbuf(400, 200, 200, 100).fill(server.MASK_COLOR)

    def test_shows_that_part_at_full_size_or_larger(self):
        data, size = self.desktop.zoom(200, 100, 100, 50)
        self.assertEqual(size, (800, 400))
        self.assertEqual({pixel(data, 1, 1), pixel(data, 798, 398)}, {HIDDEN})
        self.assertEqual(self.desktop.zoom(0, 0, 1000, 500)[1], (1366, 683))

    def test_coordinates_still_belong_to_the_screenshot(self):
        self.desktop.zoom(200, 100, 100, 50)
        self.assertEqual(self.desktop._point(200, 100), (200, 100))

    def test_an_area_over_the_edge_is_cut_off(self):
        self.assertEqual(self.desktop.zoom(900, 400, 500, 500)[1], (800, 800))

    def test_nothing_to_zoom_into(self):
        with self.assertRaisesRegex(DesktopError, "outside"):
            self.desktop.zoom(1000, 0, 10, 10)
        with self.assertRaisesRegex(DesktopError, "empty"):
            self.desktop.zoom(0, 0, 0, 10)
        self.desktop.view = None
        with self.assertRaisesRegex(DesktopError, "Take a screenshot first"):
            self.desktop.zoom(0, 0, 10, 10)


def save_screen(width, height, gap):
    """A PNG like the extension's screen picture: red, with a transparent gap."""
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
    image.fill(0xFF0000FF)
    left, top, gap_width, gap_height = gap
    image.new_subpixbuf(left, top, gap_width, gap_height).fill(0x00000000)
    handle, path = tempfile.mkstemp(suffix=".png")
    os.close(handle)
    image.savev(path, "png", [], [])
    return path


@unittest.skipUnless(Gst.ElementFactory.find("pngenc"), "needs the GStreamer png encoder")
class DrawnScreenTests(unittest.TestCase):
    """The extension draws the screen without Claude and a wallpaper to fill the gap."""

    def setUp(self):
        self.desktop = active_desktop()
        stream(self.desktop, None)  # the stream must not be needed
        self.files = []
        self.asked = []
        self.places = []
        mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        self.asked.append(method)
        if method != "Screen":
            return None
        self.places.append(args)
        self.files = [save_screen(1366, 768, (100, 100, 200, 100)),
                      save_picture(1366, 768, 0x0000FFFF)]
        return tuple(self.files)

    def test_the_wallpaper_shows_where_the_chat_window_was(self):
        data, size = self.desktop.screenshot()
        self.assertEqual(size, (1366, 768))
        self.assertEqual(pixel(data, 200, 150), (0, 0, 255))
        self.assertEqual(pixel(data, 50, 50), (255, 0, 0))
        self.assertEqual(pixel(data, 400, 150), (255, 0, 0))
        self.assertEqual(self.desktop.view, (0, 0, 1366, 768, 1366, 768))

    def test_nothing_is_blanked_and_the_stream_is_not_used(self):
        self.desktop.screenshot()
        self.assertEqual(self.asked, ["Screen"])

    def test_the_picture_files_are_deleted_after_reading(self):
        self.desktop.screenshot()
        self.assertEqual([os.path.exists(path) for path in self.files], [False, False])

    def test_a_2x_screen_keeps_its_scale(self):
        self.desktop.screens = [monitor(width=683, height=384)]
        with mock.patch.object(server, "shell", return_value=(
                save_screen(1366, 768, (0, 0, 10, 10)), save_picture(1366, 768, 0x0000FFFF))):
            _, size = self.desktop.screenshot()
        self.assertEqual(size, (1366, 768))
        self.assertEqual(self.desktop.view, (0, 0, 683, 384, 1366, 768))

    def test_another_monitor(self):
        self.desktop.screens = [monitor(), monitor(43, x=1366, y=100)]
        self.desktop.screenshot(monitor=2)
        self.assertEqual(self.desktop.view, (1366, 100, 1366, 768, 1366, 768))
        self.assertEqual(self.places, [(1366, 100)])
        for number in (0, 3):
            with self.assertRaisesRegex(DesktopError, "The user shares 2"):
                self.desktop.screenshot(monitor=number)

    def test_only_the_first_monitor_has_the_stream_to_fall_back_on(self):
        self.desktop.screens = [monitor(), monitor(43, x=1366)]
        with mock.patch.object(server, "shell", return_value=("", "")):
            with self.assertRaisesRegex(DesktopError, "Could not capture"):
                self.desktop.screenshot(monitor=2)

    def test_a_screen_that_cannot_be_drawn_falls_back_to_blanking(self):
        stream(self.desktop, make_frame(1366, 768, fill=255))
        replies = {"Screen": ("", ""), "Masked": ("[[0, 0, 50, 50]]",)}
        with mock.patch.object(server, "shell", side_effect=lambda method, *_: replies[method]):
            data, _ = self.desktop.screenshot()
        self.assertEqual(pixel(data, 100, 100), WHITE)
        self.assertEqual(pixel(data, 10, 10), HIDDEN)


@unittest.skipUnless(Gst.ElementFactory.find("pngenc"), "needs the GStreamer png encoder")
class HiddenAreaTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        stream(self.desktop, make_frame(2732, 1536, fill=255))
        self.masked = []
        mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        mock.patch.object(server, "windows", return_value=[
            open_window(7, x=100, y=50, width=400, height=300),
        ]).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        return (json.dumps(self.masked),) if method == "Masked" else None

    def test_areas_count_from_the_corner_of_the_monitor(self):
        self.desktop.screens = [monitor(x=1000, y=100)]
        self.masked = [[1100, 150, 400, 300]]
        data, _ = self.desktop.screenshot()
        self.assertEqual(pixel(data, 300, 200), HIDDEN)
        self.assertEqual(pixel(data, 50, 25), WHITE)

    def test_the_listed_area_is_blanked_and_the_rest_is_kept(self):
        self.masked = [[100, 50, 400, 300]]
        data, _ = self.desktop.screenshot()
        self.assertEqual(pixel(data, 300, 200), HIDDEN)
        self.assertEqual(pixel(data, 50, 50), WHITE)
        self.assertEqual(pixel(data, 600, 400), WHITE)

    def test_several_areas(self):
        self.masked = [[0, 0, 100, 100], [1000, 500, 200, 200]]
        data, _ = self.desktop.screenshot()
        self.assertEqual(pixel(data, 50, 50), HIDDEN)
        self.assertEqual(pixel(data, 1100, 600), HIDDEN)
        self.assertEqual(pixel(data, 500, 300), WHITE)

    def test_areas_partly_or_wholly_off_screen_are_handled(self):
        self.masked = [[-50, -50, 100, 100], [5000, 5000, 10, 10], [1300, 700, 500, 500]]
        data, _ = self.desktop.screenshot()
        self.assertEqual(pixel(data, 10, 10), HIDDEN)
        self.assertEqual(pixel(data, 1350, 750), HIDDEN)
        self.assertEqual(pixel(data, 600, 400), WHITE)

    def test_no_picture_without_knowing_what_is_private(self):
        with mock.patch.object(server, "shell", return_value=None):
            with self.assertRaisesRegex(DesktopError, "extension ended this session"):
                self.desktop.screenshot()


if __name__ == "__main__":
    unittest.main()
