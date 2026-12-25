"""A plain window for the tests. usage: fake_window.py <app id> <title> <width> <height> [colour]

It writes what happens to it to $TEST_SESSION/<app id>: button presses and typed text."""

import os
import signal
import sys

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLibUnix", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, GLibUnix, Gtk  # noqa: E402

app_id, title, width, height = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
colour = sys.argv[5] if len(sys.argv) > 5 else "#808080"
log = os.path.join(os.environ["TEST_SESSION"], app_id)


def note(line):
    with open(log, "a") as file:
        file.write(line + "\n")


def activate(app):
    style = Gtk.CssProvider()
    style.load_from_string(f".body {{ background: {colour}; }}")
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    window = Gtk.ApplicationWindow(application=app, title=title,
                                   default_width=width, default_height=height)
    window.set_titlebar(Gtk.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
    box.add_css_class("body")
    entry = Gtk.Entry(placeholder_text="Field")
    entry.connect("changed", lambda e: note(f"text {e.get_text()}"))
    button = Gtk.Button(label="Go", vexpand=True)
    button.connect("clicked", lambda _: note("pressed"))
    opener = Gtk.Button(label="Open another")
    opener.connect("clicked", lambda _: Gtk.Window(
        application=app, title=f"{title} 2", default_width=300, default_height=200).present())
    menu = Gtk.MenuButton(label="Menu", popover=Gtk.Popover(child=Gtk.Button(label="Item")))
    chooser = Gtk.Button(label="Choose file")
    chooser.connect("clicked", lambda _: Gtk.FileDialog().open(window, None, lambda *_: None))
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _c, value, *_: note(f"key {Gdk.keyval_name(value)}"))
    window.add_controller(keys)
    for child in (entry, button, opener, menu, chooser):
        box.append(child)
    window.set_child(box)
    window.present()
    # the tests open the menu with a signal, as a user would with the mouse
    GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: menu.popup() or True)


app = Gtk.Application(application_id=app_id)
app.connect("activate", activate)
app.run([])
