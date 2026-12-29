"""Unit tests for quitting running Hamster instances via D-Bus."""

import os
import sys
import unittest

sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "../src")))

import dbus

from hamster.lib.dbus import (
    GUI_BUS_NAME,
    STORAGE_BUS_NAME,
    WINDOW_SERVER_BUS_NAME,
    quit_running_instances,
)

GUI_PATH = "/org/gnome/Hamster/GUI"
STORAGE_PATH = "/org/gnome/Hamster"
WINDOW_PATH = "/org/gnome/Hamster/WindowServer"


class FakeObject:
    def __init__(self, bus, name, path):
        self.bus = bus
        self.name = name
        self.path = path
        self.calls = []
        self.remove_on_quit = True
        self.error = None

    def _record(self, method, kwargs):
        self.calls.append((self.path, method, kwargs))
        if self.error is not None:
            raise self.error
        if self.remove_on_quit:
            self.bus.owners.discard(self.name)

    def Activate(self, action_name, parameter, platform_data,
                 dbus_interface=None):
        self._record("Activate", {
            "action": action_name,
            "parameter": parameter,
            "platform_data": platform_data,
            "dbus_interface": dbus_interface,
        })

    def Quit(self, dbus_interface=None):
        self._record("Quit", {"dbus_interface": dbus_interface})


class FakeBus:
    def __init__(self, owners=()):
        self.owners = set(owners)
        self.objects = {}
        self.get_object_calls = []

    def name_has_owner(self, name):
        return name in self.owners

    def get_object(self, name, path):
        self.get_object_calls.append((name, path))
        key = (name, path)
        if key not in self.objects:
            self.objects[key] = FakeObject(self, name, path)
        return self.objects[key]


class TestQuitRunningInstances(unittest.TestCase):

    def test_no_owners(self):
        bus = FakeBus()
        self.assertEqual(quit_running_instances(timeout=0, bus=bus), [])
        self.assertEqual(bus.get_object_calls, [])

    def test_all_present(self):
        bus = FakeBus([
            GUI_BUS_NAME, STORAGE_BUS_NAME, WINDOW_SERVER_BUS_NAME,
        ])
        self.assertEqual(quit_running_instances(timeout=0, bus=bus), [])

        self.assertEqual(
            set(bus.get_object_calls),
            {
                (GUI_BUS_NAME, GUI_PATH),
                (STORAGE_BUS_NAME, STORAGE_PATH),
                (WINDOW_SERVER_BUS_NAME, WINDOW_PATH),
            },
        )

        gui = bus.objects[(GUI_BUS_NAME, GUI_PATH)]
        self.assertEqual(len(gui.calls), 1)
        path, method, kwargs = gui.calls[0]
        self.assertEqual(path, GUI_PATH)
        self.assertEqual(method, "Activate")
        self.assertEqual(kwargs["action"], "quit")
        self.assertIsInstance(kwargs["parameter"], dbus.Array)
        self.assertEqual(kwargs["parameter"].signature, "v")
        self.assertEqual(len(kwargs["parameter"]), 0)
        self.assertIsInstance(kwargs["platform_data"], dbus.Dictionary)
        self.assertEqual(kwargs["platform_data"].signature, "sv")
        self.assertEqual(kwargs["dbus_interface"], "org.gtk.Actions")

        storage = bus.objects[(STORAGE_BUS_NAME, STORAGE_PATH)]
        self.assertEqual(len(storage.calls), 1)
        path, method, kwargs = storage.calls[0]
        self.assertEqual(path, STORAGE_PATH)
        self.assertEqual(method, "Quit")
        self.assertEqual(kwargs["dbus_interface"], STORAGE_BUS_NAME)

        window = bus.objects[(WINDOW_SERVER_BUS_NAME, WINDOW_PATH)]
        self.assertEqual(len(window.calls), 1)
        path, method, kwargs = window.calls[0]
        self.assertEqual(path, WINDOW_PATH)
        self.assertEqual(method, "Quit")
        self.assertEqual(kwargs["dbus_interface"], STORAGE_BUS_NAME)

    def test_owner_remains_after_timeout(self):
        bus = FakeBus([
            GUI_BUS_NAME, STORAGE_BUS_NAME, WINDOW_SERVER_BUS_NAME,
        ])
        bus.get_object(STORAGE_BUS_NAME, STORAGE_PATH).remove_on_quit = False

        failed = quit_running_instances(timeout=0.01, bus=bus)
        self.assertEqual(failed, [STORAGE_BUS_NAME])
        self.assertEqual(
            set(bus.get_object_calls),
            {
                (GUI_BUS_NAME, GUI_PATH),
                (STORAGE_BUS_NAME, STORAGE_PATH),
                (WINDOW_SERVER_BUS_NAME, WINDOW_PATH),
            },
        )

    def test_dbus_exception_does_not_stop_other_targets(self):
        bus = FakeBus([
            GUI_BUS_NAME, STORAGE_BUS_NAME, WINDOW_SERVER_BUS_NAME,
        ])
        gui = bus.get_object(GUI_BUS_NAME, GUI_PATH)
        gui.error = dbus.DBusException("boom")

        failed = quit_running_instances(timeout=0.01, bus=bus)
        self.assertEqual(failed, [GUI_BUS_NAME])
        self.assertEqual(
            set(bus.get_object_calls),
            {
                (GUI_BUS_NAME, GUI_PATH),
                (STORAGE_BUS_NAME, STORAGE_PATH),
                (WINDOW_SERVER_BUS_NAME, WINDOW_PATH),
            },
        )
        self.assertEqual(len(gui.calls), 1)
        self.assertEqual(
            len(bus.objects[(STORAGE_BUS_NAME, STORAGE_PATH)].calls), 1
        )
        self.assertEqual(
            len(bus.objects[(WINDOW_SERVER_BUS_NAME, WINDOW_PATH)].calls), 1
        )


if __name__ == "__main__":
    unittest.main()
