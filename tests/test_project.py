import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import server

from .helpers import model_tools

ROOT = Path(__file__).resolve().parent.parent


def read(path):
    return (ROOT / path).read_text()


def extension_methods():
    """Method names with the types of their input arguments, from the D-Bus XML."""
    methods = {}
    for name, body in re.findall(r'<method name="(\w+)"\s*(?:/>|>(.*?)</method>)', read("extension/extension.js"), re.S):
        methods[name] = "".join(re.findall(r'type="(\w)" direction="in"', body))
    return methods


class ExtensionContractTests(unittest.TestCase):
    def test_server_only_calls_methods_the_extension_exports(self):
        called = set(re.findall(r'\bshell\("(\w+)"', read("server.py")))
        self.assertEqual(called, set(extension_methods()))

    def test_versions_agree(self):
        self.assertEqual(json.loads(read("extension/metadata.json"))["version-name"], server.VERSION)

    def test_argument_types_match_the_calls(self):
        sent = dict(re.findall(r'\bshell\("(\w+)", "\((\w+)\)"', read("server.py")))
        exported = {name: types for name, types in extension_methods().items() if types}
        self.assertEqual(sent, exported)

    def test_every_exported_method_is_implemented(self):
        source = read("extension/extension.js")
        for name in extension_methods():
            with self.subTest(method=name):
                self.assertRegex(source, rf"\n    {name}(Async)?\(")

    def test_every_style_class_the_extension_uses_is_defined(self):
        used = set(re.findall(r"style_class: '([\w-]+)'", read("extension/extension.js")))
        defined = set(re.findall(r"^\.([\w-]+)\s*{", read("extension/stylesheet.css"), re.M))
        self.assertTrue(used)
        self.assertEqual(used, defined)

    def test_windows_carry_the_fields_the_server_reads(self):
        source = read("extension/extension.js")
        listing = source[source.index("    Windows()"):source.index("    Allow(")] \
            + source[source.index("    _app(window)"):source.index("    _isClaude(")]
        for field in ("id", "pid", "app", "name", "title", "showing", "x", "y", "width", "height"):
            with self.subTest(field=field):
                self.assertRegex(listing, rf"\b{field}\b")


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.metadata = json.loads(read("extension/metadata.json"))

    def test_required_fields(self):
        for key in ("uuid", "name", "description", "shell-version"):
            self.assertIn(key, self.metadata)

    def test_targets_gnome_50(self):
        self.assertIn("50", self.metadata["shell-version"])

    def test_installer_uses_the_same_uuid(self):
        uuid = self.metadata["uuid"]
        self.assertGreaterEqual(read("install.sh").count(uuid), 2)
        self.assertIn(uuid, read("README.md"))

    def test_cursor_image_is_valid_svg(self):
        self.assertTrue(ET.fromstring(read("extension/cursor.svg")).tag.endswith("svg"))


class ReleaseTests(unittest.TestCase):
    def test_server_version_matches_the_changelog(self):
        changelog = re.search(r"^## (\d+\.\d+\.\d+)", read("CHANGELOG.md"), re.M).group(1)
        reply = server.handle(None, {"method": "initialize"})
        self.assertEqual(reply["serverInfo"]["version"], changelog)

    def test_readme_lists_every_tool(self):
        documented = set(re.findall(r"^\| `(\w+)` \|", read("README.md"), re.M))
        self.assertEqual(documented, {tool["name"] for tool in model_tools()})

    def test_revoke_launcher_runs_the_installed_server(self):
        launcher = read("computer-use-revoke.desktop.in")
        self.assertIn("--revoke", launcher)
        self.assertIn("@SERVER@", launcher)

    def test_the_saved_permission_is_never_committed(self):
        self.assertLessEqual({"restore_token", "permissions.json"}, set(read(".gitignore").split()))


if __name__ == "__main__":
    unittest.main()
