import json
import os
import stat
import sys
import tempfile
import unittest
from io import StringIO
from unittest import mock

from gi.repository import GLib

import server
from server import DesktopError

from .helpers import active_desktop, idle_desktop


class TokenFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "restore_token")
        patcher = mock.patch.object(server, "TOKEN_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_token_when_nothing_was_saved(self):
        self.assertIsNone(server.saved_token())

    def test_saved_token_is_read_back(self):
        server.save_token("abc123")
        self.assertEqual(server.saved_token(), "abc123")

    def test_token_file_is_private(self):
        server.save_token("abc123")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_saving_a_shorter_token_leaves_nothing_of_the_old_one(self):
        server.save_token("a-much-longer-token")
        server.save_token("short")
        self.assertEqual(server.saved_token(), "short")

    def test_whitespace_around_the_token_is_ignored(self):
        with open(self.path, "w") as file:
            file.write("abc\n")
        self.assertEqual(server.saved_token(), "abc")


class RevokeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "restore_token")
        self.bus = mock.Mock()
        for patcher in (mock.patch.object(server, "TOKEN_FILE", self.path),
                        mock.patch.object(server, "CHOICES_FILE", os.path.join(folder.name, "permissions.json")),
                        mock.patch.object(server, "session_bus", return_value=self.bus)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_nothing_to_revoke(self):
        self.assertEqual(server.revoke(), "There is no saved screen permission.")
        self.bus.call_sync.assert_not_called()

    def test_removes_the_grant_from_gnome_and_the_file(self):
        server.save_token("tok")
        message = server.revoke()
        self.assertEqual(message, "Screen permission removed. GNOME will ask again next time.")
        self.assertFalse(os.path.exists(self.path))
        args = self.bus.call_sync.call_args.args
        self.assertEqual(args[:4], (server.STORE, server.STORE_PATH, server.STORE, "Delete"))
        self.assertEqual(args[4].unpack(), ("remote-desktop", "tok"))

    def test_file_is_removed_even_if_gnome_already_forgot_the_grant(self):
        server.save_token("tok")
        self.bus.call_sync.side_effect = GLib.Error("gone")
        server.revoke()
        self.assertFalse(os.path.exists(self.path))
        self.assertIsNone(server.saved_token())

    def test_command_line_flag_reports_with_a_notification(self):
        with mock.patch.object(sys, "argv", ["server.py", "--revoke"]), \
                mock.patch.dict(os.environ), \
                mock.patch.object(server, "revoke", return_value="done"), \
                mock.patch.object(server.subprocess, "run") as run, \
                mock.patch("sys.stdout", new_callable=StringIO) as out:
            server.main()
        self.assertEqual(out.getvalue(), "done\n")
        run.assert_called_once_with(["notify-send", "Computer use", "done"], check=False)


class SettledTests(unittest.TestCase):
    """What the user settled in the chat counts from then on."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, file in (("CHOICES_FILE", "permissions.json"), ("TOKEN_FILE", "restore_token")):
            mock.patch.object(server, name, os.path.join(folder.name, file)).start()
        mock.patch.object(server, "shell").start()
        mock.patch.object(server, "app_id", side_effect=lambda app: (app, app.title())).start()
        mock.patch.object(server, "find_installed", side_effect=lambda name: name.lower()).start()
        self.ask = mock.patch.object(server, "ask", return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        self.desktop = self.chat()

    def chat(self):
        desktop = active_desktop()
        desktop.may_take_over = None
        return desktop

    def settle(self, what, answer):
        self.desktop.set_permission(what, answer)
        self.ask.reset_mock()

    def test_the_answer_names_the_app_that_was_found(self):
        self.assertIn("never for Mail", self.desktop.set_permission("mail", "never"))

    def test_one_app(self):
        self.settle("Files", "always")
        chat = self.chat()
        chat._need("files", "Files")
        self.ask.assert_not_called()
        chat._need("mail", "Mail")
        chat._ask_for_control()
        self.assertEqual(self.ask.call_count, 2)

    def test_everything(self):
        self.settle("everything", "always")
        chat = self.chat()
        chat._need("files", "Files")
        chat._ask_for_control()
        self.ask.assert_not_called()

    def test_never(self):
        self.settle("Mail", "never")
        self.settle("everything", "always")
        self.settle("mouse", "never")
        chat = self.chat()
        with self.assertRaisesRegex(DesktopError, "never wants Mail"):
            chat._need("mail", "Mail")
        with self.assertRaisesRegex(DesktopError, "does not want their mouse"):
            chat._ask_for_control()
        self.ask.assert_not_called()

    def test_only_allowing_needs_a_confirmation(self):
        self.ask.return_value = False
        for answer in (False, None):
            self.ask.return_value = answer
            with self.assertRaisesRegex(DesktopError, "nothing was changed"):
                self.desktop.set_permission("everything", "always")
        self.assertEqual(server.app_choice("files"), "ask")
        self.ask.reset_mock()
        self.desktop.set_permission("Files", "never")
        self.desktop.set_permission("everything", "ask")
        self.ask.assert_not_called()

    def test_asking_again_counts_in_this_chat_too(self):
        for undo in (lambda: self.settle("Files", "ask"), lambda: self.settle("everything", "ask")):
            self.settle("everything", "always")
            self.desktop._need("files", "Files")
            undo()
            self.assertNotIn("files", self.desktop.allowed)
            self.desktop._need("files", "Files")
            self.ask.assert_called_once()

    def test_revoking_forgets_the_choices(self):
        self.settle("everything", "always")
        server.revoke()
        self.assertEqual((server.app_choice("files"), server.mouse_choice()), ("ask", "ask"))

    def test_what_is_off_limits_stays_so(self):
        self.settle("everything", "always")
        with self.assertRaisesRegex(DesktopError, "off limits"):
            self.desktop._need("gnome-shell", "GNOME")
        with mock.patch.object(server, "runs_commands", return_value=True), \
                self.assertRaisesRegex(DesktopError, "can run commands"):
            self.desktop._need_typing("terminal", "Terminal")


class AskingTests(unittest.TestCase):
    """Every app is asked about once in a chat."""

    def setUp(self):
        self.desktop = active_desktop()
        self.ask = mock.patch.object(server, "ask", return_value=True).start()
        self.shell = mock.patch.object(server, "shell").start()
        self.addCleanup(mock.patch.stopall)

    def test_an_allowed_app_is_not_asked_about_again(self):
        self.desktop._need("files", "Files")
        self.desktop._need("files", "Files")
        self.ask.assert_called_once_with("Let Claude use Files?", "")
        self.shell.assert_called_once_with("Allow", "(s)", '["calc", "files"]')

    def test_a_refusal_sticks(self):
        self.ask.return_value = False
        for _ in range(2):
            with self.assertRaisesRegex(server.DesktopError, "did not allow Files"):
                self.desktop._need("files", "Files")
        self.ask.assert_called_once()
        self.assertNotIn("files", self.desktop.allowed)

    def test_no_answer_can_be_asked_again(self):
        self.ask.return_value = None
        for _ in range(2):
            with self.assertRaisesRegex(server.DesktopError, "has not answered"):
                self.desktop._need("files", "Files")
        self.assertEqual(self.ask.call_count, 2)

    def test_claude_and_the_system_are_never_asked_about(self):
        for app in ("claude-desktop", "gnome-shell", "xdg-desktop-portal-gnome"):
            with self.subTest(app=app):
                with self.assertRaisesRegex(server.DesktopError, "off limits"):
                    self.desktop._need(app, app)
        self.ask.assert_not_called()

    def test_an_answer_after_the_session_ended_does_not_count(self):
        def end(*_):
            self.desktop.session = None
            return True

        self.ask.side_effect = end
        with self.assertRaisesRegex(server.DesktopError, "No active desktop session"):
            self.desktop._need("files", "Files")
        self.assertNotIn("files", self.desktop.allowed)


class RiskTests(unittest.TestCase):
    def warning(self, kinds):
        with mock.patch.object(server, "categories", return_value=set(kinds.split(";"))):
            return server.warning("app"), server.runs_commands("app")

    def test_terminals_and_code_editors_run_commands(self):
        for kinds in ("System;TerminalEmulator", "Development;IDE", "TextEditor;Development"):
            with self.subTest(kinds=kinds):
                text, runs = self.warning(kinds)
                self.assertTrue(runs)
                self.assertIn("run commands", text)

    def test_other_apps_do_not(self):
        for kinds, word in (("Network;WebBrowser", "signed in"), ("GTK;Settings", "computer works"),
                            ("GTK;FileManager", "delete"), ("GTK;TextEditor", ""), ("", "")):
            with self.subTest(kinds=kinds):
                text, runs = self.warning(kinds)
                self.assertFalse(runs)
                self.assertIn(word, text)

    def test_an_app_that_is_not_installed_has_no_categories(self):
        self.assertEqual(server.categories("no.such.app"), set())


class StartTests(unittest.TestCase):
    def setUp(self):
        self.desktop = idle_desktop()
        self.shell = mock.patch.object(server, "shell", return_value=(server.VERSION,)).start()
        self.lock = mock.patch.object(server, "bus_name", return_value=1).start()
        self.request = mock.patch.object(self.desktop, "_request", side_effect=server.DesktopError("asked")).start()
        mock.patch.object(server, "session_bus").start()
        self.addCleanup(mock.patch.stopall)

    def test_an_old_or_missing_extension_is_explained_before_asking_for_the_screen(self):
        for reply, words in ((None, "not loaded"), (("0.1.0",), "still running version 0.1.0")):
            with self.subTest(reply=reply):
                self.shell.return_value = reply
                with self.assertRaisesRegex(server.DesktopError, words):
                    self.desktop.start()
        self.request.assert_not_called()

    def test_another_chat_using_the_desktop(self):
        self.lock.return_value = 3
        with self.assertRaisesRegex(server.DesktopError, "Another chat"):
            self.desktop.start()
        self.request.assert_not_called()

    def test_the_lock_is_given_back_when_starting_fails(self):
        with self.assertRaisesRegex(server.DesktopError, "asked"):
            self.desktop.start()
        self.assertEqual([call.args[0] for call in self.lock.call_args_list], ["RequestName", "ReleaseName"])
        self.assertFalse(self.desktop.locked)

    def test_a_session_the_user_stopped_needs_a_new_yes(self):
        self.desktop._closed()
        with mock.patch.object(server, "ask", return_value=False) as ask:
            with self.assertRaisesRegex(server.DesktopError, "user stopped the session"):
                self.desktop.start()
        ask.assert_called_once()
        self.request.assert_not_called()


class ExtensionCallTests(unittest.TestCase):
    def setUp(self):
        self.bus = mock.Mock()
        patcher = mock.patch.object(server, "session_bus", return_value=self.bus)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_calls_the_extension_on_the_session_bus(self):
        self.bus.call_sync.return_value.unpack.return_value = ("reply",)
        self.assertEqual(server.shell("Windows"), ("reply",))
        args = self.bus.call_sync.call_args.args
        self.assertEqual(args[:5], ("org.gnome.Shell", "/local/ComputerUse",
                                    "local.ComputerUse", "Windows", None))

    def test_arguments_are_sent_with_the_given_signature(self):
        server.shell("Point", "(ddb)", 1.5, 2.5, True)
        self.assertEqual(self.bus.call_sync.call_args.args[4].unpack(), (1.5, 2.5, True))

    def test_missing_extension_gives_none(self):
        self.bus.call_sync.side_effect = GLib.Error("no such object")
        self.assertIsNone(server.shell("Begin"))

    def test_windows_are_parsed(self):
        listing = [{"id": 1, "app": "calc"}]
        with mock.patch.object(server, "shell", return_value=(json.dumps(listing),)):
            self.assertEqual(server.windows(), listing)

    def test_windows_explains_a_missing_extension(self):
        with mock.patch.object(server, "shell", return_value=None):
            with self.assertRaisesRegex(server.DesktopError, "extension ended this session"):
                server.windows()


if __name__ == "__main__":
    unittest.main()
