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
            with self.assertRaisesRegex(server.DesktopError, "extension is not loaded"):
                server.windows()


if __name__ == "__main__":
    unittest.main()
