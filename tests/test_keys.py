import unittest

import server
from server import DesktopError, KEYS, char_keysym, parse_combo


class CharKeysymTests(unittest.TestCase):
    def test_ascii_is_its_own_code(self):
        self.assertEqual(char_keysym("a"), 0x61)
        self.assertEqual(char_keysym("~"), 0x7E)

    def test_latin1_is_its_own_code(self):
        self.assertEqual(char_keysym("é"), 0xE9)

    def test_newline_and_tab_are_keys(self):
        self.assertEqual(char_keysym("\n"), KEYS["enter"])
        self.assertEqual(char_keysym("\t"), KEYS["tab"])

    def test_other_unicode_uses_the_unicode_range(self):
        self.assertEqual(char_keysym("€"), 0x01000000 | 0x20AC)

    def test_control_characters_are_refused(self):
        for char in ("\x01", "\x1b", "\x7f", "\x85"):
            with self.subTest(char=char):
                with self.assertRaises(DesktopError):
                    char_keysym(char)


class ParseComboTests(unittest.TestCase):
    def test_single_named_key(self):
        self.assertEqual(parse_combo("Enter"), [KEYS["enter"]])
        self.assertEqual(parse_combo("f5"), [0xFFC2])

    def test_single_letter_keeps_its_case(self):
        self.assertEqual(parse_combo("A"), [ord("A")])

    def test_shortcut_lowercases_the_letter(self):
        self.assertEqual(parse_combo("Ctrl+Shift+T"), [KEYS["ctrl"], KEYS["shift"], ord("t")])

    def test_plus_key_alone(self):
        self.assertEqual(parse_combo("+"), [ord("+")])

    def test_plus_key_in_a_shortcut(self):
        self.assertEqual(parse_combo("ctrl++"), [KEYS["ctrl"], ord("+")])

    def test_aliases_share_a_code(self):
        self.assertEqual(parse_combo("control"), parse_combo("ctrl"))
        self.assertEqual(parse_combo("win"), parse_combo("super"))
        self.assertEqual(parse_combo("esc"), parse_combo("escape"))

    def test_unknown_key_is_refused(self):
        for combo in ("hyper", "ctrl+", "ctrl+nope"):
            with self.subTest(combo=combo):
                with self.assertRaisesRegex(DesktopError, "Unknown key"):
                    parse_combo(combo)

    def test_every_function_key_exists(self):
        for number in range(1, 13):
            self.assertIn(f"f{number}", server.KEYS)


if __name__ == "__main__":
    unittest.main()
