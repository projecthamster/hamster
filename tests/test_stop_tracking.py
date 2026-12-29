"""Tests for the StopTracking D-Bus method and its timestamp convention.

The service object is not exported on any bus, so no D-Bus daemon is needed.
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import time
import unittest
from calendar import timegm
from unittest.mock import MagicMock, patch

SRC = os.path.realpath(os.path.join(os.path.dirname(__file__), "../src"))
sys.path.insert(0, SRC)

import dbus
import dbus.service

from hamster import client
from hamster.lib import datetime as dt
from hamster.lib.fact import Fact, FactError
from hamster.storage import db

NOW = dt.datetime(2024, 1, 15, 12, 0)
START = dt.datetime(2024, 1, 15, 11, 30)
END = dt.datetime(2024, 1, 15, 11, 50)
ZONES = ("UTC", "Europe/Berlin", "America/New_York")


def load_service():
    spec = importlib.util.spec_from_file_location(
        "hamster_service_under_test", os.path.join(SRC, "hamster-service.py"))
    module = importlib.util.module_from_spec(spec)
    with patch.object(dbus, "SessionBus", MagicMock()), \
         patch("dbus.mainloop.glib.DBusGMainLoop"), \
         patch("hamster.lib.dbus.DBusMainLoop"):
        spec.loader.exec_module(module)
    return module


class StopTrackingTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_service()

    def setUp(self):
        # Cleanups run in reverse order: restore TZ, then call tzset.
        self.addCleanup(time.tzset)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        now = patch.object(dt.datetime, "now", return_value=NOW)
        now.start()
        self.addCleanup(now.stop)

    def service(self, zone):
        os.environ["TZ"] = zone
        time.tzset()
        tmpdir = tempfile.mkdtemp(prefix="hamster-stop-")
        self.addCleanup(shutil.rmtree, tmpdir, True)
        service = self.module.Storage.__new__(self.module.Storage)
        dbus.service.Object.__init__(service)
        db.Storage.__init__(service, unsorted_localized="", database_dir=tmpdir)
        self.addCleanup(lambda: service.con and service.con.close())
        self.fact_id = service.add_fact(Fact(activity="work", start_time=START))
        return service

    def check_all_zones(self, stop, expected_end):
        for zone in ZONES:
            with self.subTest(zone=zone):
                service = self.service(zone)
                stop(service)
                self.assertEqual(service.get_fact(self.fact_id).end_time,
                                 expected_end)

    def test_wall_clock_timestamp_round_trips(self):
        # Same encoding as the GNOME Shell and Cinnamon extensions:
        # Date.UTC(local year, month, day, hours, minutes, seconds)
        self.check_all_zones(
            lambda service: service.StopTracking(timegm(END.timetuple())), END)

    def test_zero_means_now(self):
        self.check_all_zones(lambda service: service.StopTracking(0), NOW)

    def test_client_end_time_round_trips(self):
        self.check_all_zones(
            lambda service: client.Storage.stop_tracking(
                MagicMock(conn=service), END), END)

    def test_client_without_end_time_sends_zero(self):
        proxy = MagicMock()
        client.Storage.stop_tracking(proxy)
        proxy.conn.StopTracking.assert_called_once_with(0)

    def test_end_before_start_keeps_fact(self):
        # A true Unix timestamp east of UTC decodes to before the start
        # (issue 775); it must be rejected, not delete the activity.
        service = self.service("Europe/Berlin")
        with patch.object(service, "facts_changed") as facts_changed:
            with self.assertRaises(FactError):
                service.StopTracking(int(END.timestamp()))
        facts_changed.assert_not_called()
        self.assertIsNone(service.get_fact(self.fact_id).end_time)

    def test_under_one_minute_is_still_discarded(self):
        service = self.service("Europe/Berlin")
        service.StopTracking(timegm(START.timetuple()))
        self.assertEqual(service.get_todays_facts(), [])
