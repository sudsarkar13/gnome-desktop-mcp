import base64
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

HERE = Path(__file__).resolve().parent
FOLDER = Path(os.environ["TEST_SESSION"])
APPS = Path(os.environ["HOME"], ".local/share/applications")


def install(app_id, name, command="true", categories=""):
    APPS.mkdir(parents=True, exist_ok=True)
    entry = APPS / f"{app_id}.desktop"
    entry.write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={command}\nCategories={categories}\n")
    return entry


for colour in ("green", "blue"):  # apps can only be asked for by name if they are installed
    install(f"test.{colour}", f"test.{colour}")


class ToolError(Exception):
    pass


class Server:
    """The real server, driven over stdin and stdout like a client does."""

    def __init__(self):
        script = Path(os.environ["HOME"], "server.py")
        shutil.copy(HERE.parent / "server.py", script)
        self.process = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, bufsize=0)
        self.number = 0
        self.pending = b""
        self.answers = None  # what to answer to questions in the chat
        self.asked = []

    def ask_in_chat(self, *answers):
        """Be a client that can show questions, with a person who gives these answers."""
        self.answers = list(answers)
        self.write({"id": 0, "method": "initialize", "params": {"capabilities": {"elicitation": {}}}})
        self.read()

    def write(self, message):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")

    def send(self, tool, /, **arguments):
        self.number += 1
        self.write({"id": self.number, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})

    def read(self, timeout=25):
        end = time.monotonic() + timeout
        while b"\n" not in self.pending:
            if not select.select([self.process.stdout], [], [], max(0, end - time.monotonic()))[0]:
                raise TimeoutError("no answer from the server")
            self.pending += os.read(self.process.stdout.fileno(), 1 << 20)
        line, self.pending = self.pending.split(b"\n", 1)
        message = json.loads(line)
        if message.get("method") == "elicitation/create":
            self.asked.append(message["params"]["message"])
            answer = self.answers.pop(0)
            if answer:
                self.write({"id": message["id"], "result": answer})
            return self.read(timeout)
        return message["result"]

    def receive(self, timeout=25):
        result = self.read(timeout)
        text = result["content"][-1]["text"]
        if result.get("isError"):
            raise ToolError(text)
        picture = next((block for block in result["content"] if block["type"] == "image"), None)
        return Picture(picture["data"]) if picture else text

    def __call__(self, tool, /, **arguments):
        self.send(tool, **arguments)
        return self.receive()

    def windows(self):
        """Window ids by app name."""
        lines = [line.split(" ", 1) for line in self("list_windows").splitlines()]
        return {rest.split(":")[0]: int(number) for number, rest in lines}

    def element(self, app, name):
        for line in self("list_elements", app=app).splitlines():
            number, rest = line.split(" ", 1)
            if repr(name) in rest:
                return int(number)
        raise AssertionError(f"{app} has no control named {name}")

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:  # still waiting for an answer
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


class Picture:
    def __init__(self, data):
        loader = GdkPixbuf.PixbufLoader()
        loader.write(base64.b64decode(data))
        loader.close()
        self.image = loader.get_pixbuf()
        self.size = (self.image.get_width(), self.image.get_height())
        self.data = self.image.get_pixels()

    def pixel(self, x, y):
        start = y * self.image.get_rowstride() + x * self.image.get_n_channels()
        return "#%02x%02x%02x" % tuple(self.data[start:start + 3])

    def find(self, colour):
        """The middle of an area of this colour, or None."""
        spots = [(x, y) for y in range(0, self.size[1], 6) for x in range(0, self.size[0], 6)
                 if self.pixel(x, y) == colour]
        return spots[len(spots) // 2] if spots else None


def question(apps, reason=""):
    """How the question about these apps reads in a notification."""
    return " ".join(filter(None, ("Claude wants to use:", apps, reason, "Allowed until this chat ends.")))


def shell(method, signature=None, *args):
    """Call the extension as some other program would."""
    return Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        "org.gnome.Shell", "/local/ComputerUse", "local.ComputerUse", method,
        GLib.Variant(signature, args) if signature else None, None,
        Gio.DBusCallFlags.NONE, 5000, None).unpack()


def evaluate(code):
    """Run code inside GNOME Shell."""
    done, reply = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        "org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval",
        GLib.Variant("(s)", (code,)), None, Gio.DBusCallFlags.NONE, 5000, None).unpack()
    if not done:
        raise AssertionError(reply)
    return json.loads(reply) if reply else None


def find_window(title):
    return f"global.get_window_actors().map(a => a.meta_window).find(w => w.title === {json.dumps(title)})"


def use_window(title):
    """Switch to a window the way a person does in the overview."""
    evaluate(f"Main.overview.show(); Main.activateWindow({find_window(title)}); 0")
    wait_for(lambda: not evaluate("Main.overview.visible"))


def open_menu(program):
    program.send_signal(signal.SIGUSR1)
    time.sleep(0.7)


def in_front():
    """The title of the window that has the keyboard."""
    return evaluate("global.display.focus_window?.title ?? null")


def extension(code):
    """Look at something inside the extension, called `it` in the code."""
    return evaluate("(it => " + code + ")(Main.extensionManager.lookup('computer-use@local').stateObj)")


KEYBOARD = """
    const {Clutter} = imports.gi;
    globalThis.keyboard ??= Clutter.get_default_backend().get_default_seat()
        .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
    const tap = key => [1, 0].forEach(state =>
        globalThis.keyboard.notify_keyval(GLib.get_monotonic_time(), key, state));
"""


def press_escape():
    """The user's own Esc key. A new keyboard loses its first key, so another goes first."""
    evaluate(KEYBOARD + "tap(Clutter.KEY_Shift_L); 0")
    time.sleep(0.3)
    evaluate(KEYBOARD + "tap(Clutter.KEY_Escape); 0")


def alt_tab():
    evaluate(KEYBOARD + "tap(Clutter.KEY_Shift_L); 0")
    time.sleep(0.3)
    for key, state in (("Alt_L", 1), ("Tab", 1), ("Tab", 0), ("Alt_L", 0)):
        evaluate(KEYBOARD + f"keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter.KEY_{key}, {state}); 0")
        time.sleep(0.1)


def stop_sharing():
    """Press the stop button in the top bar."""
    evaluate("Main.panel.statusArea.screenSharing._stopSharing(); 0")
    time.sleep(1)


def wait_for(check, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError("it did not happen in time")


class DesktopTestCase(unittest.TestCase):
    """Gives each test its own server and a person answering "Allow"."""

    def setUp(self):
        for name in ("questions", "answer"):
            (FOLDER / name).unlink(missing_ok=True)
        Path(os.environ["HOME"], "permissions.json").unlink(missing_ok=True)
        self.answer("Allow")
        self.programs = []
        self.run_program(HERE / "user.py")
        evaluate("Main.overview.hide(); 0")  # GNOME starts in it
        wait_for(lambda: not evaluate("Main.overview.visible"))
        self.server = Server()
        self.addCleanup(self.clean_up)  # runs even if the rest of a setUp fails

    def clean_up(self):
        self.server.close()
        for program in self.programs:
            program.kill()
            program.wait()
        errors = [line for line in (FOLDER / "logs/shell").read_text().splitlines()
                  if "JS ERROR" in line and "computer-use" in line]
        self.assertEqual(errors, [])

    def run_program(self, script, *arguments):
        program = subprocess.Popen([sys.executable, str(script), *arguments], stdout=subprocess.DEVNULL,
                                   env={**os.environ, "GDK_DEBUG": "portals"})
        self.programs.append(program)
        return program

    def window(self, app_id, title, width=400, height=300, colour="#808080"):
        log = FOLDER / app_id
        log.unlink(missing_ok=True)
        program = self.run_program(HERE / "fake_window.py", app_id, title, str(width), str(height), colour)
        wait_for(lambda: evaluate(f"!!{find_window(title)}"))
        time.sleep(1)
        return program, lambda: log.read_text().splitlines() if log.exists() else []

    def start(self, *apps, server=None):
        return (server or self.server)("request_access", apps=apps or ["Calculator"], reason="To test.")

    def click(self, x, y):
        self.server("request_full_control", reason="To test.")
        self.server("left_click", coordinate=[x, y])

    def answer(self, text):
        (FOLDER / "answer").write_text(text)

    def questions(self):
        file = FOLDER / "questions"
        return file.read_text().splitlines() if file.exists() else []
