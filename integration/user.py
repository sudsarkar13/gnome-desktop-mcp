"""Plays the person at the computer: accepts GNOME's sharing dialog and answers
the server's notifications. What to answer is read from $TEST_SESSION/answer, and
every question that was asked is added to $TEST_SESSION/questions."""

import json
import os
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

FOLDER = os.environ["TEST_SESSION"]
BUTTON = ("button", "push button")


def nodes(node, depth=0):
    """Everything on screen. Hidden parts are skipped, because GNOME has a lot of them."""
    yield node
    if depth < 40:
        for index in range(node.get_child_count()):
            child = node.get_child_at_index(index)
            if child and showing(child):
                yield from nodes(child, depth + 1)


def press(node):
    action = node.get_action_iface()
    if action and action.get_n_actions():
        Atspi.Action.do_action(node, 0)
        return True
    return False


def showing(node):
    return node.get_state_set().contains(Atspi.StateType.SHOWING)


def accept_sharing(app):
    found = list(nodes(app))
    share = next((n for n in found if n.get_role_name() in BUTTON and n.get_name() == "Share"), None)
    if not share:
        return
    for node in found:
        states = node.get_state_set()
        chosen = states.contains(Atspi.StateType.CHECKED) or states.contains(Atspi.StateType.PRESSED)
        if node.get_role_name() in ("toggle button", "switch") and not chosen:
            press(node)
            time.sleep(0.3)  # a switch is listed twice, so let the second one catch up
    press(share)
    time.sleep(1)  # GTK can crash when the dialog is read while it closes


PRESS = """(() => {
    const {_notification: notification, _banner: banner} = Main.messageTray;
    const buttons = [];
    const collect = actor => {
        if (actor.label === %s)
            buttons.push(actor);
        actor.get_children().forEach(collect);
    };
    if (!banner || !/^(Let )?Claude /.test(notification.title))
        return '';
    collect(banner);
    if (!buttons.length)
        return '';
    const text = `${notification.title} ${notification.body ?? ''}`.trim().replace(/\\s+/g, ' ');
    buttons[0].emit('clicked', 1);
    return text;
})()"""


def answer_question():
    with open(os.path.join(FOLDER, "answer")) as file:
        wanted = file.read()
    done, reply = bus.call_sync(
        "org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval",
        GLib.Variant("(s)", (PRESS % json.dumps(wanted),)), None, 0, 5000, None).unpack()
    question = json.loads(reply) if done and reply else ""
    if question:
        with open(os.path.join(FOLDER, "questions"), "a") as file:
            file.write(question + "\n")


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
while True:
    time.sleep(0.2)
    desktop = Atspi.get_desktop(0)
    try:
        answer_question()
        for index in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(index)
            if app and app.get_name() == "xdg-desktop-portal-gnome":
                app.clear_cache()
                accept_sharing(app)
    except GLib.Error:
        pass  # it closed while being read
