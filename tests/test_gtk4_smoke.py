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

    def test_horizontal_bar_chart_hit_test(self):
        from hamster.lib import datetime as dt
        from hamster.overview import HorizontalBarChart

        chart = HorizontalBarChart()
        chart.x = 10
        chart.y = 5
        chart.alloc_w = 300
        values = [
            ("a very long activity name", dt.timedelta(hours=1)),
            ("another activity", dt.timedelta(minutes=30)),
        ]
        chart.set_values(values)
        row_h = chart.label_height * 1.5

        self.assertIs(chart.value_at_scene_pos(10 + 20, 5 + 1), values[0])
        self.assertIs(
            chart.value_at_scene_pos(10 + 20, 5 + int(row_h) + 1), values[1])
        self.assertIsNone(chart.value_at_scene_pos(10 - 1, 5 + 1))
        self.assertIsNone(chart.value_at_scene_pos(10 + 301, 5 + 1))
        self.assertIsNone(chart.value_at_scene_pos(10 + 20, 5 - 1))
        self.assertIsNone(
            chart.value_at_scene_pos(10 + 20, 5 + int(2 * row_h) + 1))

        chart.visible = False
        self.assertIsNone(chart.value_at_scene_pos(10 + 20, 5 + 1))
        chart.visible = True
        chart.set_values([])
        self.assertIsNone(chart.value_at_scene_pos(10 + 20, 5 + 1))

        no_alloc = HorizontalBarChart()
        no_alloc.set_values(values)
        self.assertIsNone(no_alloc.value_at_scene_pos(20, 1))

    def test_horizontal_bar_chart_set_values_height(self):
        from hamster.lib import datetime as dt
        from hamster.overview import HorizontalBarChart

        chart = HorizontalBarChart()
        row_h = chart.label_height * 1.5
        values = [
            ("first", dt.timedelta(hours=1)),
            ("second", dt.timedelta(minutes=30)),
            ("third", dt.timedelta(minutes=10)),
        ]
        chart.set_values(values)
        self.assertEqual(chart.height, int(len(values) * row_h))
        chart.set_values([])
        self.assertEqual(chart.height, 0)

    def test_totals_expanded_height(self):
        from hamster.lib import datetime as dt
        from hamster.overview import Totals

        class FakeChart:
            label_height = 20

            def __init__(self, rows=0):
                self.values = [
                    ("activity %d" % i, dt.timedelta(minutes=i + 1))
                    for i in range(rows)
                ]

        def make_totals(activity_rows=0, category_rows=0, tag_rows=0):
            totals = type("FakeTotals", (), {
                "EXPANDED_CHROME_HEIGHT": Totals.EXPANDED_CHROME_HEIGHT,
            })()
            totals.activities_chart = FakeChart(activity_rows)
            totals.categories_chart = FakeChart(category_rows)
            totals.tag_chart = FakeChart(tag_rows)
            return totals

        row_h = FakeChart.label_height * 1.5
        empty = Totals.expanded_height(make_totals())
        self.assertGreaterEqual(empty, 100)
        self.assertGreaterEqual(empty, Totals.EXPANDED_CHROME_HEIGHT)

        one = make_totals(activity_rows=1)
        h1 = Totals.expanded_height(one)
        self.assertGreater(h1, empty)
        self.assertGreaterEqual(h1, int(row_h + 100))

        ten = make_totals(activity_rows=1, category_rows=10)
        h10 = Totals.expanded_height(ten)
        self.assertGreater(h10, h1)
        self.assertGreaterEqual(h10, int(10 * row_h + 100))

        fifteen = make_totals(activity_rows=1, category_rows=10,
                              tag_rows=15)
        h15 = Totals.expanded_height(fifteen)
        self.assertGreater(h15, h10)
        self.assertGreaterEqual(h15, int(15 * row_h + 100))

    def test_totals_paned_position(self):
        from hamster.overview import totals_paned_position

        # collapsed 70px stats area in a 500px paned with a 1px handle
        pos = totals_paned_position(500, 70, handle_width=1)
        self.assertEqual(pos, 429)
        self.assertEqual(500 - pos - 1, 70)

        # handle margin keeps the end viewport at the requested height
        self.assertEqual(totals_paned_position(500, 70, handle_width=2), 428)

        # tall expanded stats area leaves the 120px minimum for facts
        pos = totals_paned_position(500, 895, handle_width=1)
        self.assertEqual(pos, 120)
        self.assertEqual(500 - pos - 1, 379)

        # tiny or unallocated paned heights never produce negative positions
        self.assertEqual(totals_paned_position(121, 70, handle_width=1), 50)
        self.assertEqual(totals_paned_position(50, 70, handle_width=1), 0)
        self.assertEqual(totals_paned_position(0, 70, handle_width=1), 0)
        self.assertEqual(totals_paned_position(-5, 70, handle_width=1), 0)

    def test_totals_query_tooltip_handler(self):
        from hamster.lib import datetime as dt
        from hamster.overview import Totals

        class FakeTooltip:
            text = None

            def set_text(self, text):
                self.text = text

        class FakeChart:
            def __init__(self, hit):
                self.hit = hit

            def value_at_scene_pos(self, x, y):
                return self.hit

        hit = ("a very long activity name",
               dt.timedelta(hours=1, minutes=5))
        tooltip = FakeTooltip()
        scene = type("FakeTotals", (), {})()
        scene.collapsed = True
        scene.activities_chart = FakeChart(hit)
        scene.categories_chart = FakeChart(None)
        scene.tag_chart = FakeChart(None)

        self.assertFalse(
            Totals.on_query_tooltip(scene, None, 10, 10, False, tooltip))
        self.assertIsNone(tooltip.text)

        scene.collapsed = False
        self.assertTrue(
            Totals.on_query_tooltip(scene, None, 10, 10, False, tooltip))
        self.assertEqual(tooltip.text, "a very long activity name (01:05)")

        scene.activities_chart = FakeChart(None)
        self.assertFalse(
            Totals.on_query_tooltip(scene, None, 10, 10, False, tooltip))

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
