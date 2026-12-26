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

from .helpers import idle_desktop

METHODS = {
    "request_access": "request_access", "request_full_control": "request_full_control",
    "stop_session": "stop", "open_application": "open_app", "list_windows": "list_windows",
    "screenshot": "screenshot", "zoom": "zoom", "list_elements": "list_elements", "press": "press",
    "set_text": "set_text", "left_click_drag": "drag", "mouse_move": "mouse_move",
    "left_mouse_down": "hold_button", "left_mouse_up": "release_button", "cursor_position": "cursor_position",
    "scroll": "scroll", "type": "type_text", "key": "press_key", "hold_key": "hold_key", "wait": "wait",
    "set_permission": "set_permission", **dict.fromkeys(server.CLICKS, "click"),
}
SAMPLES = {"integer": 1, "number": 1, "string": "x", "array": [1, 1]}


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
        self.assertEqual(result["capabilities"], {"tools": {}})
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
        self.assertTrue(self.call("zoom")["isError"])
        self.assertTrue(self.call("left_click", {"coordinate": [1, 1], "colour": "red"})["isError"])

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
        self.assertEqual(set(names), {*METHODS, "computer_batch"})

    def test_schemas_describe_what_the_methods_take(self):
        for name, method in METHODS.items():
            with self.subTest(tool=name):
                schema = next(tool for tool in server.TOOLS if tool["name"] == name)["inputSchema"]
                parameters = inspect.signature(getattr(server.Desktop, method)).parameters
                accepted = set(parameters) - {"self", *(("button", "count") if name in server.CLICKS else ())}
                required = {name for name in accepted if parameters[name].default is parameters[name].empty}
                self.assertFalse(schema["additionalProperties"])
                self.assertLessEqual(set(schema["properties"]), accepted)
                self.assertEqual(set(schema["required"]), required)

    def test_text_limits_match_what_the_server_enforces(self):
        for name in ("type", "set_text"):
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
        self.assertEqual(destructive, {
            "press", "set_text", *server.CLICKS, "left_click_drag", "left_mouse_down", "left_mouse_up", "type",
            "key", "hold_key", "computer_batch"})

    def test_every_tool_reaches_its_method(self):
        for tool in server.TOOLS[:-1]:
            name = tool["name"]
            with self.subTest(tool=name):
                desktop = mock.MagicMock()
                desktop.screenshot.return_value = desktop.zoom.return_value = (b"png", (10, 5))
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
            if tool["name"] in (*server.CLICKS, "left_click_drag", "mouse_move", "scroll", "type", "key", "hold_key"):
                with self.subTest(tool=tool["name"]):
                    self.assertIn("Needs full control", tool["description"])
                    self.assertFalse(tool["annotations"]["readOnlyHint"])


class OfficialToolTests(unittest.TestCase):
    """The names and arguments are those of computer_toolset_20260801."""

    MEMBERS = {
        "screenshot": (), "zoom": ("region",), "left_click": ("coordinate", "text"),
        "right_click": ("coordinate", "text"), "middle_click": ("coordinate", "text"),
        "double_click": ("coordinate", "text"), "triple_click": ("coordinate", "text"),
        "left_click_drag": ("start_coordinate", "coordinate", "text"), "mouse_move": ("coordinate",),
        "left_mouse_down": (), "left_mouse_up": (), "cursor_position": (),
        "scroll": ("scroll_direction", "scroll_amount", "coordinate", "text"), "type": ("text",),
        "key": ("text", "repeat"), "hold_key": ("text", "duration"), "wait": ("duration",),
    }

    def test_every_member_is_there(self):
        tools = {tool["name"]: tool["inputSchema"] for tool in server.TOOLS}
        for name, arguments in self.MEMBERS.items():
            with self.subTest(member=name):
                extra = {"window", "monitor"} if name == "screenshot" else set()
                self.assertEqual(set(tools[name]["properties"]) - extra, set(arguments))


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.desktop = mock.MagicMock(picture="picture", view="before", view_window=1, just_allowed=[])
        self.desktop.screenshot.side_effect = self.screenshot
        self.seen = []
        self.desktop.click.side_effect = lambda *_, **__: self.seen.append(self.desktop.view)

    def screenshot(self, **_):
        self.desktop.view = "after"
        return b"png", (10, 5)

    def run_batch(self, *actions):
        result = server.handle(self.desktop, {"method": "tools/call", "params": {
            "name": "computer_batch", "arguments": {"actions": list(actions)}}})
        return result, [block.get("text", block["type"]) for block in result["content"]]

    def test_actions_run_in_order(self):
        result, texts = self.run_batch({"action": "left_click", "coordinate": [1, 2]}, {"action": "type", "text": "hi"},
                                       {"action": "screenshot"})
        self.assertNotIn("isError", result)
        self.assertEqual(texts[2:], ["image", "Screenshot is 10x5."])
        self.desktop.click.assert_called_once_with("left", 1, coordinate=[1, 2])
        self.desktop.type_text.assert_called_once_with(text="hi")

    def test_it_stops_at_the_first_failure(self):
        self.desktop.type_text.side_effect = server.DesktopError("no focus")
        result, texts = self.run_batch({"action": "wait", "duration": 1}, {"action": "type", "text": "hi"},
                                       {"action": "key", "text": "Return"})
        self.assertTrue(result["isError"])
        self.assertEqual(texts[1:], ["type: Error: no focus",
                                     "key: Not executed: an earlier computer action in this turn failed."])
        self.desktop.press_key.assert_not_called()

    def test_coordinates_belong_to_the_screenshot_from_before(self):
        click = {"action": "left_click", "coordinate": [1, 1]}
        self.run_batch(click, {"action": "screenshot"}, click)
        self.assertEqual(self.seen, ["before", "before"])
        self.assertEqual(self.desktop.view, "after")

    def test_without_one_they_belong_to_the_first_in_the_batch(self):
        self.desktop.picture = self.desktop.view = None
        self.run_batch({"action": "screenshot"}, {"action": "left_click", "coordinate": [1, 1]})
        self.assertEqual(self.seen, ["after"])

    def test_an_app_allowed_on_the_way_is_mentioned_where_it_was(self):
        self.desktop.open_app.side_effect = lambda **_: self.desktop.just_allowed.append("Files")
        _, texts = self.run_batch({"action": "open_application", "app": "Files"}, {"action": "screenshot"})
        self.assertEqual(texts, ["The user was just asked and allowed Files.",
                                 "Done. Check the result before the next step.", "image", "Screenshot is 10x5."])

    def test_questions_are_not_for_batches(self):
        for name in (*server.ALONE, "computer_batch", None):
            with self.subTest(name=name):
                self.assertTrue(self.run_batch({"action": name})[0]["isError"])
        self.desktop.request_full_control.assert_not_called()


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
