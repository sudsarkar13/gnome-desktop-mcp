import io
import unittest
from unittest import mock

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gst", "1.0")
from gi.repository import GdkPixbuf, Gst

import server
from server import DesktopError

from .helpers import active_desktop, quiet_time


def make_frame(width, height):
    buffer = Gst.Buffer.new_wrapped(bytes(width * height * 4))
    caps = Gst.Caps.from_string(
        f"video/x-raw,format=RGBx,width={width},height={height},framerate=0/1")
    return Gst.Sample.new(buffer, caps, None, None)


class FakeSink:
    def __init__(self, sample):
        self.sample = sample

    def emit(self, name, timeout):
        return self.sample


def picture_size(data):
    loader = GdkPixbuf.PixbufLoader()
    loader.write(data)
    loader.close()
    image = loader.get_pixbuf()
    return image.get_width(), image.get_height()


@unittest.skipUnless(Gst.ElementFactory.find("pngenc"), "needs the GStreamer png encoder")
class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        # a 2x screen: 1366x768 logical pixels, 2732x1536 in the frame
        self.desktop.screen_size = (1366, 768)
        self.desktop.sink = FakeSink(make_frame(2732, 1536))
        self.shell = mock.patch.object(server, "shell").start()
        self.windows = mock.patch.object(server, "windows", return_value=[
            {"id": 7, "x": 100, "y": 50, "width": 400, "height": 300},
            {"id": 8, "x": 0, "y": 0, "width": 1000, "height": 600},
        ]).start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def test_whole_screen_is_scaled_down_to_the_size_limit(self):
        data, size = self.desktop.screenshot()
        self.assertEqual(size, (1366, 768))
        self.assertEqual(picture_size(data), (1366, 768))
        self.assertEqual(self.desktop.view, (0, 0, 1366, 768, 1366, 768))

    def test_window_is_cut_out_of_the_frame(self):
        data, size = self.desktop.screenshot(window=7)
        self.assertEqual(size, (800, 600))
        self.assertEqual(picture_size(data), (800, 600))
        self.assertEqual(self.desktop.view, (100, 50, 400, 300, 800, 600))
        self.shell.assert_called_once_with("Raise", "(u)", 7)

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
        self.shell.assert_not_called()

    def test_no_picture_yet(self):
        self.desktop.sink = FakeSink(None)
        with self.assertRaisesRegex(DesktopError, "No picture received"):
            self.desktop.screenshot()

    def test_the_last_picture_is_reused_when_no_new_one_arrives(self):
        self.desktop.screenshot()
        self.desktop.sink = FakeSink(None)
        _, size = self.desktop.screenshot()
        self.assertEqual(size, (1366, 768))


if __name__ == "__main__":
    unittest.main()
