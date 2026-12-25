import json
import unittest
from types import SimpleNamespace
from unittest import mock

import server
from server import DesktopError

from .helpers import Atspi, FakeNode, active_desktop, open_window, quiet_time

SHOWING = Atspi.StateType.SHOWING
CHECKED = Atspi.StateType.CHECKED
EDITABLE = Atspi.StateType.EDITABLE


def desktop_with(*apps):
    return mock.patch.object(Atspi, "get_desktop", return_value=FakeNode(children=apps))


def app(name, *windows):
    return FakeNode(role="application", name=name, children=windows)


def window(title, *controls):
    return FakeNode(role="frame", name=title, children=controls)


class OffLimitsTests(unittest.TestCase):
    def test_claude_and_system_prompts_are_off_limits(self):
        for name in ("Claude", "claude-desktop", "xdg-desktop-portal-gnome", "gnome-shell", "polkit-gnome"):
            with self.subTest(name=name):
                self.assertTrue(server.off_limits(name))

    def test_other_apps_are_fine(self):
        self.assertFalse(server.off_limits("Calculator"))
        self.assertFalse(server.off_limits(""))


class FindAppsTests(unittest.TestCase):
    def test_matches_the_app_name_or_a_window_title(self):
        calculator = app("gnome-calculator", window("Calculator"))
        editor = app("gedit", window("notes.txt - Text Editor"))
        with desktop_with(calculator, editor):
            self.assertEqual(server.find_apps("CALC"), [calculator])
            self.assertEqual(server.find_apps("notes"), [editor])
            self.assertEqual(server.find_apps("missing"), [])

    def test_off_limits_apps_are_never_found(self):
        claude = app("Claude", window("Claude"))
        shell = app("gnome-shell", window("Activities"))
        with desktop_with(claude, shell):
            self.assertEqual(server.find_apps("claude"), [])
            self.assertEqual(server.find_apps("activities"), [])


class WalkTests(unittest.TestCase):
    def test_visits_every_node_once(self):
        leaf = FakeNode(name="leaf")
        root = FakeNode(children=[FakeNode(children=[leaf]), FakeNode()])
        self.assertEqual(len(list(server.walk(root))), 4)

    def test_stops_at_a_fixed_depth(self):
        node = FakeNode()
        for _ in range(60):
            node = FakeNode(children=[node])
        self.assertEqual(len(list(server.walk(node))), 31)


class LabelTests(unittest.TestCase):
    def test_name_comes_first(self):
        self.assertEqual(server.label(FakeNode(name="OK", description="confirm")), "OK")

    def test_falls_back_to_a_label_inside(self):
        node = FakeNode(name="", children=[FakeNode(role="label", name="Volume")])
        self.assertEqual(server.label(node), "Volume")

    def test_falls_back_to_the_description(self):
        self.assertEqual(server.label(FakeNode(name="", description="Close")), "Close")


class ListElementsTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        mock.patch.object(server, "windows", return_value=[open_window()]).start()
        self.addCleanup(mock.patch.stopall)

    def listing(self, *controls):
        with desktop_with(app("calc", window("Calculator", *controls))):
            return self.desktop.list_elements("calc")

    def test_lists_pressable_controls_with_numbers(self):
        text = self.listing(FakeNode(name="7"), FakeNode(role="switch", name="Dark"))
        self.assertEqual(text, "0 button '7'\n1 switch 'Dark'")
        self.assertEqual([node.name for node in self.desktop.elements], ["7", "Dark"])

    def test_checked_controls_are_marked(self):
        text = self.listing(FakeNode(role="check box", name="Wrap", states=(SHOWING, CHECKED)))
        self.assertEqual(text, "0 check box 'Wrap' (on)")

    def test_controls_without_an_action_are_mouse_only(self):
        text = self.listing(FakeNode(role="list item", name="Row", actions=None))
        self.assertEqual(text, "0 list item 'Row' (mouse only)")

    def test_text_fields_need_no_action(self):
        text = self.listing(FakeNode(role="text", name="Name", states=(SHOWING, EDITABLE), actions=None))
        self.assertEqual(text, "0 text 'Name'")

    def test_hidden_and_plain_nodes_are_skipped(self):
        text = self.listing(FakeNode(name="Hidden", states=()), FakeNode(role="label", name="Title"),
                            FakeNode(name="Shown"))
        self.assertEqual(text, "0 button 'Shown'")

    def test_the_list_is_capped(self):
        text = self.listing(*(FakeNode(name=str(n)) for n in range(server.MAX_ELEMENTS + 50)))
        self.assertEqual(len(text.splitlines()), server.MAX_ELEMENTS)
        self.assertEqual(len(self.desktop.elements), server.MAX_ELEMENTS)

    def test_an_app_without_controls_says_so(self):
        self.assertIn("No controls found", self.listing(FakeNode(role="label", name="Title")))

    def test_unknown_app(self):
        with desktop_with():
            with self.assertRaisesRegex(DesktopError, "No app matching"):
                self.desktop.list_elements("nothing")

    def test_a_new_listing_replaces_the_old_numbers(self):
        self.listing(FakeNode(name="old"))
        self.listing(FakeNode(name="new"))
        self.assertEqual([node.name for node in self.desktop.elements], ["new"])


class PressAndTypeTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        self.node = mock.Mock()
        self.node.get_action_iface.return_value.get_n_actions.return_value = 1
        self.desktop.elements = [self.node]
        self.atspi = mock.patch.object(server, "Atspi").start()
        self.cursor = mock.patch.object(self.desktop, "_show_cursor_on").start()
        mock.patch.object(self.desktop, "_identify", return_value=("calc", "Calculator")).start()
        self.addCleanup(mock.patch.stopall)

    def test_press_moves_the_cursor_then_presses(self):
        self.atspi.Action.do_action.return_value = True
        self.desktop.press(0)
        self.cursor.assert_called_once_with(self.node)
        self.atspi.Action.do_action.assert_called_once_with(self.node, 0)

    def test_press_reports_a_refusal(self):
        self.atspi.Action.do_action.return_value = False
        with self.assertRaisesRegex(DesktopError, "did not accept"):
            self.desktop.press(0)

    def test_mouse_only_controls_are_not_pressed(self):
        self.node.get_action_iface.return_value = None
        with self.assertRaisesRegex(DesktopError, "only responds to the mouse"):
            self.desktop.press(0)
        self.atspi.Action.do_action.assert_not_called()

    def test_unknown_element_numbers(self):
        for number in (-1, 1):
            with self.subTest(number=number):
                with self.assertRaisesRegex(DesktopError, "Unknown element"):
                    self.desktop.press(number)
                with self.assertRaisesRegex(DesktopError, "Unknown element"):
                    self.desktop.set_text(number, "x")

    def test_set_text_replaces_the_contents(self):
        self.atspi.EditableText.set_text_contents.return_value = True
        self.desktop.set_text(0, "hello")
        self.atspi.EditableText.set_text_contents.assert_called_once_with(self.node, "hello")

    def test_set_text_on_a_field_that_cannot_be_filled(self):
        self.node.get_editable_text_iface.return_value = None
        with self.assertRaisesRegex(DesktopError, "can't be filled"):
            self.desktop.set_text(0, "hello")

    def test_set_text_refused_by_the_app(self):
        self.atspi.EditableText.set_text_contents.return_value = False
        with self.assertRaisesRegex(DesktopError, "can't be filled"):
            self.desktop.set_text(0, "hello")


class ShowCursorTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        self.calls = []
        self.windows = [
            {"id": 1, "pid": 99, "x": 0, "y": 0},
            {"id": 2, "pid": 7, "x": 100, "y": 200},
            {"id": 3, "pid": 7, "x": 300, "y": 400},
        ]
        self.node = mock.Mock()
        self.node.get_application.return_value.get_process_id.return_value = 7
        self.node.get_component_iface.return_value.get_extents.return_value = \
            SimpleNamespace(x=10, y=20, width=40, height=60)
        mock.patch.object(server, "shell", side_effect=self.fake_shell).start()
        mock.patch.object(server, "Atspi").start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def fake_shell(self, method, signature=None, *args):
        self.calls.append((method, args))
        return (json.dumps(self.windows),) if method == "Windows" else None

    def test_raises_the_apps_top_window_and_points_at_the_centre(self):
        self.desktop._show_cursor_on(self.node)
        self.assertEqual(self.calls[1:], [("Raise", (3,)), ("Point", (330, 450, True))])

    def test_does_nothing_if_the_app_has_no_window(self):
        self.windows = [{"id": 1, "pid": 99, "x": 0, "y": 0}]
        self.desktop._show_cursor_on(self.node)
        self.assertEqual([call[0] for call in self.calls], ["Windows"])

    def test_does_nothing_without_the_extension(self):
        with mock.patch.object(server, "shell", return_value=None) as shell:
            self.desktop._show_cursor_on(self.node)
        shell.assert_called_once_with("Windows")

    def test_does_nothing_for_a_control_without_a_position(self):
        self.node.get_component_iface.return_value = None
        self.desktop._show_cursor_on(self.node)
        self.assertEqual([call[0] for call in self.calls], ["Windows"])


class OpenAppTests(unittest.TestCase):
    def setUp(self):
        self.desktop = active_desktop()
        self.gio = mock.patch.object(server, "Gio").start()
        self.asked = mock.patch.object(server, "ask", return_value=True).start()
        mock.patch.object(server, "shell").start()
        quiet_time()
        self.addCleanup(mock.patch.stopall)

    def apps(self, *names):
        found = []
        for name in names:
            entry = mock.Mock()
            entry.get_name.return_value = name
            entry.get_id.return_value = f"test.{name}.desktop"
            entry.should_show.return_value = True
            found.append(entry)
        self.gio.AppInfo.get_all.return_value = found
        return found

    def test_exact_name_beats_a_partial_match(self):
        pro, plain = self.apps("Calculator Pro", "Calculator")
        self.desktop.open_app("calculator")
        plain.launch.assert_called_once_with([], None)
        pro.launch.assert_not_called()

    def test_partial_name_is_enough(self):
        (files,) = self.apps("Files")
        self.desktop.open_app("fil")
        files.launch.assert_called_once()

    def test_hidden_apps_are_not_launched(self):
        (hidden,) = self.apps("Secret")
        hidden.should_show.return_value = False
        with self.assertRaisesRegex(DesktopError, "No installed app"):
            self.desktop.open_app("secret")
        hidden.launch.assert_not_called()

    def test_unknown_app(self):
        self.apps("Files")
        with self.assertRaisesRegex(DesktopError, "No installed app"):
            self.desktop.open_app("nothing")

    def test_the_user_is_asked_before_it_opens(self):
        (files,) = self.apps("Files")
        self.asked.return_value = False
        with self.assertRaisesRegex(DesktopError, "did not allow Files"):
            self.desktop.open_app("files")
        files.launch.assert_not_called()
        self.asked.return_value = True
        self.desktop.denied.clear()
        self.desktop.open_app("files")
        self.assertIn("test.Files", self.desktop.allowed)

    def test_claude_is_off_limits(self):
        (claude,) = self.apps("Claude")
        with self.assertRaisesRegex(DesktopError, "off limits"):
            self.desktop.open_app("Claude")
        claude.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
