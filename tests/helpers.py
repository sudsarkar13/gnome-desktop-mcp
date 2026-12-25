import warnings
from unittest import mock

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

import server


def idle_desktop():
    # PyGObject's event loop hook warns on newer Pythons whenever the main context runs.
    # The test runner resets warning filters, so this has to happen while a test runs.
    warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"gi\.events")
    return server.Desktop()


def active_desktop():
    """A Desktop that looks like it has a running session, without any portal."""
    desktop = idle_desktop()
    desktop.session = "/session"
    desktop.screens = [monitor()]
    desktop.view = (0, 0, 1000, 500, 500, 250)
    desktop.allowed = {"calc"}
    desktop.keyboard_awake = desktop.may_take_over = True
    return desktop


def monitor(node=42, x=0, y=0, width=1366, height=768):
    return {"node": node, "x": x, "y": y, "width": width, "height": height}


def open_window(number=1, app="calc", title="Calculator", x=0, y=0, width=1000, height=500, **more):
    """A window the way the extension lists it."""
    return {"id": number, "pid": number, "app": app, "name": app.title(), "title": title,
            "showing": True, "x": x, "y": y, "width": width, "height": height} | more


def model_tools():
    """The tools without the one only the card in the chat uses."""
    return [tool for tool in server.TOOLS if tool["name"] != "preview"]


def quiet_time():
    patcher = mock.patch.object(server.time, "sleep")
    patcher.start()
    return patcher


class FakeActions:
    def __init__(self, count):
        self.count = count

    def get_n_actions(self):
        return self.count


class FakeStates:
    def __init__(self, states):
        self.states = set(states)

    def contains(self, state):
        return state in self.states


class FakeNode:
    """Stands in for an Atspi.Accessible."""

    def __init__(self, role="button", name="", states=(Atspi.StateType.SHOWING,),
                 actions=1, children=(), description="", fillable=True):
        self.role = role
        self.name = name
        self.states = states
        self.actions = actions
        self.kids = list(children)
        self.description = description
        self.fillable = fillable

    def get_name(self):
        return self.name

    def get_process_id(self):
        return 1

    def get_description(self):
        return self.description

    def get_role_name(self):
        return self.role

    def get_state_set(self):
        return FakeStates(self.states)

    def get_action_iface(self):
        return None if self.actions is None else FakeActions(self.actions)

    def get_editable_text_iface(self):
        return self.fillable or None

    def get_relation_set(self):
        return []

    def get_child_count(self):
        return len(self.kids)

    def get_child_at_index(self, index):
        return self.kids[index]
