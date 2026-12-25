import inspect
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import server

from .helpers import idle_desktop, model_tools

METHODS = {
    "start_session": "start", "stop_session": "stop", "open_app": "open_app",
    "list_windows": "list_windows", "screenshot": "screenshot", "zoom": "zoom",
    "list_elements": "list_elements", "press": "press", "set_text": "set_text",
    "click": "click", "move_mouse": "move_mouse", "drag": "drag", "scroll": "scroll",
    "type_text": "type_text", "press_key": "press_key", "preview": "preview",
    "set_permission": "set_permission",
}
SAMPLES = {"integer": 1, "string": "x"}


def sample_arguments(tool):
    properties = tool["inputSchema"]["properties"]
    return {name: SAMPLES[properties[name]["type"]] for name in tool["inputSchema"]["required"]}


class HandleTests(unittest.TestCase):
    def setUp(self):
        self.desktop = idle_desktop()

    def test_initialize_answers_with_the_clients_protocol_version(self):
        result = server.handle(self.desktop, {"method": "initialize",
                                              "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(result["protocolVersion"], "2024-11-05")
        self.assertEqual(result["serverInfo"]["name"], "linux-desktop")
        self.assertEqual(result["capabilities"], {"tools": {}, "resources": {}})
        self.assertEqual(result["instructions"], server.INSTRUCTIONS)

    def test_initialize_has_a_default_protocol_version(self):
        result = server.handle(self.desktop, {"method": "initialize"})
        self.assertEqual(result["protocolVersion"], "2025-06-18")

    def test_ping(self):
        self.assertEqual(server.handle(self.desktop, {"method": "ping"}), {})

    def test_tools_are_listed(self):
        result = server.handle(self.desktop, {"method": "tools/list"})
        self.assertEqual(result, {"tools": server.TOOLS})

    def test_unknown_method(self):
        self.assertIsNone(server.handle(self.desktop, {"method": "prompts/list"}))

    def test_the_card_can_be_read(self):
        listed = server.handle(self.desktop, {"method": "resources/list"})["resources"]
        start = next(tool for tool in server.TOOLS if tool["name"] == "start_session")
        self.assertEqual([card["uri"] for card in listed], [start["_meta"]["ui"]["resourceUri"]])
        card, = server.handle(self.desktop, {"method": "resources/read",
                                             "params": {"uri": listed[0]["uri"]}})["contents"]
        self.assertEqual(card["mimeType"], "text/html;profile=mcp-app")
        self.assertIn("<!DOCTYPE html>", card["text"])
        self.assertIsNone(server.handle(self.desktop, {"method": "resources/read",
                                                       "params": {"uri": "file:///etc/passwd"}}))

    def test_the_cards_own_tool_is_kept_from_the_model(self):
        preview = next(tool for tool in server.TOOLS if tool["name"] == "preview")
        self.assertEqual(preview["_meta"], {"ui": {"visibility": ["app"]}})
        self.assertEqual(self.call("preview")["structuredContent"]["active"], False)

    def call(self, name, arguments=None):
        params = {"name": name, "arguments": arguments} if arguments is not None else {"name": name}
        return server.handle(self.desktop, {"method": "tools/call", "params": params})

    def test_a_tool_error_is_reported_to_the_model(self):
        result = self.call("press", {"element": 3})
        self.assertTrue(result["isError"])
        self.assertTrue(result["content"][0]["text"].startswith("Error: No active desktop session"))

    def test_unknown_tool(self):
        result = self.call("format_disk")
        self.assertTrue(result["isError"])
        self.assertIn("Unknown tool", result["content"][0]["text"])

    def test_wrong_arguments_are_an_error_not_a_crash(self):
        self.assertTrue(self.call("click", {"x": 1})["isError"])
        self.assertTrue(self.call("click", {"x": 1, "y": 1, "colour": "red"})["isError"])

    def test_tool_without_arguments(self):
        result = self.call("stop_session")
        self.assertNotIn("isError", result)
        self.assertEqual(result["content"][0]["text"], "Desktop session stopped.")


class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.desktop = idle_desktop()

    def reply(self, line):
        out = StringIO()
        with redirect_stdout(out):
            server.reply_to(self.desktop, line)
        return out.getvalue()

    def test_a_request_gets_a_response_with_its_id(self):
        answer = json.loads(self.reply('{"jsonrpc":"2.0","id":7,"method":"ping"}'))
        self.assertEqual(answer, {"jsonrpc": "2.0", "id": 7, "result": {}})

    def test_the_id_may_be_a_string(self):
        answer = json.loads(self.reply('{"jsonrpc":"2.0","id":"a","method":"ping"}'))
        self.assertEqual(answer["id"], "a")

    def test_an_unknown_method_is_a_json_rpc_error(self):
        answer = json.loads(self.reply('{"jsonrpc":"2.0","id":1,"method":"nope"}'))
        self.assertEqual(answer["error"]["code"], -32601)
        self.assertNotIn("result", answer)

    def test_notifications_get_no_answer(self):
        self.assertEqual(self.reply('{"jsonrpc":"2.0","method":"notifications/initialized"}'), "")

    def test_garbage_is_ignored(self):
        for line in (b"", b"not json", b'{"id": 1}', b"[1, 2]"):
            with self.subTest(line=line):
                self.assertEqual(self.reply(line), "")

    def test_a_response_is_a_single_line(self):
        self.assertEqual(len(self.reply('{"jsonrpc":"2.0","id":1,"method":"tools/list"}').splitlines()), 1)


class ToolDefinitionTests(unittest.TestCase):
    def test_every_tool_is_known_and_has_a_unique_name(self):
        names = [tool["name"] for tool in server.TOOLS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(METHODS))

    def test_schemas_describe_what_the_methods_take(self):
        for tool in server.TOOLS:
            with self.subTest(tool=tool["name"]):
                schema = tool["inputSchema"]
                parameters = inspect.signature(getattr(server.Desktop, METHODS[tool["name"]])).parameters
                accepted = set(parameters) - {"self"}
                required = {name for name in accepted if parameters[name].default is parameters[name].empty}
                self.assertFalse(schema["additionalProperties"])
                self.assertLessEqual(set(schema["properties"]), accepted)
                self.assertEqual(set(schema["required"]), required)

    def test_text_limits_match_what_the_server_enforces(self):
        for name in ("type_text", "set_text"):
            tool = next(tool for tool in server.TOOLS if tool["name"] == name)
            self.assertEqual(tool["inputSchema"]["properties"]["text"]["maxLength"], server.MAX_TEXT)

    def test_every_tool_sets_all_four_hints(self):
        for tool in server.TOOLS:
            with self.subTest(tool=tool["name"]):
                hints = tool["annotations"]
                self.assertEqual(set(hints), {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"})
                self.assertTrue(all(type(value) is bool for value in hints.values()))
                self.assertFalse(hints["readOnlyHint"] and hints["destructiveHint"])

    def test_tools_that_can_change_things_in_an_app_are_marked(self):
        destructive = {tool["name"] for tool in server.TOOLS if tool["annotations"]["destructiveHint"]}
        self.assertEqual(destructive, {"press", "set_text", "click", "drag", "type_text", "press_key"})

    def test_every_tool_reaches_its_method(self):
        for tool in model_tools():
            name = tool["name"]
            with self.subTest(tool=name):
                desktop = mock.MagicMock()
                desktop.screenshot.return_value = desktop.zoom.return_value = (b"png", (10, 5))
                desktop.start.return_value = desktop.stop.return_value = "ok"
                server.run_tool(desktop, name, sample_arguments(tool))
                self.assertTrue(getattr(desktop, METHODS[name]).called)

    def test_a_screenshot_comes_back_as_an_image_with_its_size(self):
        desktop = mock.MagicMock()
        desktop.screenshot.return_value = (b"png", (10, 5))
        image, note = server.run_tool(desktop, "screenshot", {})
        self.assertEqual(image["type"], "image")
        self.assertEqual(image["mimeType"], "image/png")
        self.assertEqual(image["data"], "cG5n")
        self.assertEqual(note["text"], "Screenshot is 10x5.")

    def test_tools_that_use_the_real_mouse_or_keyboard_say_so(self):
        for tool in server.TOOLS:
            if tool["name"] in ("click", "move_mouse", "drag", "scroll", "type_text", "press_key"):
                with self.subTest(tool=tool["name"]):
                    self.assertFalse(tool["annotations"]["readOnlyHint"])


class ServerProcessTests(unittest.TestCase):
    """Runs the real script and talks to it over stdin and stdout, like a client does."""

    def talk(self, *lines):
        script = Path(server.__file__)
        done = subprocess.run([sys.executable, str(script)], input="".join(line + "\n" for line in lines),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def test_a_client_session(self):
        answers = self.talk(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "this is not json",
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "list_windows", "arguments": {}}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "stop_session", "arguments": {}}}),
        )
        self.assertEqual([answer["id"] for answer in answers], [1, 2, 3, 4])
        self.assertEqual(answers[0]["result"]["serverInfo"]["name"], "linux-desktop")
        self.assertEqual(len(answers[1]["result"]["tools"]), len(server.TOOLS))
        self.assertTrue(answers[2]["result"]["isError"])
        self.assertEqual(answers[3]["result"]["content"][0]["text"], "Desktop session stopped.")

    def test_exits_cleanly_when_the_client_goes_away(self):
        self.assertEqual(self.talk(), [])


if __name__ == "__main__":
    unittest.main()
