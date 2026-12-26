"""Smoke tests verifying GTK4 widgets instantiate without exceptions."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('PangoCairo', '1.0')

from gi.repository import Gtk as gtk


class TestGtk4WidgetInstantiation(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        pass

    def test_scene_creates(self):
        from hamster.lib.graphics import Scene
        scene = Scene()
        self.assertIsNotNone(scene)

    def test_scene_event_creates(self):
        from hamster.lib.graphics import SceneEvent
        event = SceneEvent(x=10, y=20, keyval=65, state=0, dy=-0.5)
        copy = event.copy()
        self.assertEqual(copy.x, 10)
        self.assertEqual(copy.keyval, 65)
        self.assertEqual(event.dy, -0.5)
        self.assertEqual(copy.dy, -0.5)

    def test_scrolled_y(self):
        from hamster.widgets.facttree import SCROLL_SPEED, scrolled_y
        # zero delta leaves position unchanged
        self.assertEqual(scrolled_y(10.0, 0.0, 100.0), 10.0)
        # negative dy scrolls up, positive dy scrolls down
        self.assertEqual(scrolled_y(50.0, -1.0, 100.0), 50.0 - SCROLL_SPEED)
        self.assertEqual(scrolled_y(10.0, 1.0, 100.0), 10.0 + SCROLL_SPEED)
        # fractional deltas keep fractional offsets
        self.assertEqual(scrolled_y(10.0, 0.5, 100.0), 10.0 + 0.5 * SCROLL_SPEED)
        self.assertIsInstance(scrolled_y(10.0, 0.5, 100.0), float)
        # clamped to the requested bounds
        self.assertEqual(scrolled_y(5.0, -1.0, 100.0), 0.0)
        self.assertEqual(scrolled_y(95.0, 1.0, 100.0), 100.0)
        # no clamping when max_y is omitted
        self.assertEqual(scrolled_y(95.0, 1.0), 95.0 + SCROLL_SPEED)

    def test_builder_loads_ui_files(self):
        data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
        for ui_file in ['date_range.ui', 'edit_activity.ui', 'preferences.ui']:
            path = os.path.join(data_dir, ui_file)
            if os.path.exists(path):
                builder = gtk.Builder()
                builder.add_from_file(path)
                self.assertIsNotNone(builder)

    def test_stats_ui_deleted(self):
        data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
        self.assertFalse(os.path.exists(os.path.join(data_dir, 'stats.ui')))

    def test_default_start_time(self):
        from hamster.edit_activity import default_start_time
        from hamster.lib import datetime as dt
        now = dt.datetime(2026, 1, 15, 14, 30)
        day = dt.hday(2026, 1, 10)
        self.assertIs(default_start_time(now), now)
        selected = default_start_time(now, day)
        self.assertEqual(selected.hday(), day)
        self.assertEqual(selected.time(), now.time())

    def test_guard_commas(self):
        from hamster.widgets.activityentry import guard_commas
        entry = gtk.Entry()
        allow = {"value": False}
        guard_commas(entry, lambda: allow["value"])

        entry.insert_text("ok", -1)
        self.assertEqual(entry.get_text(), "ok")

        entry.insert_text("a,b", -1)
        self.assertEqual(entry.get_text(), "ok")

        entry.set_text("")
        entry.insert_text(",", -1)
        self.assertEqual(entry.get_text(), "")

        allow["value"] = True
        entry.set_text("legacy, value")
        self.assertEqual(entry.get_text(), "legacy, value")


if __name__ == '__main__':
    unittest.main()
