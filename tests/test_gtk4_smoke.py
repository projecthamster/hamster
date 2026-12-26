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

    def test_range_pick_selected_day(self):
        from hamster.lib import datetime as dt
        from hamster.widgets.dates import RangePick

        class FakeGDate:
            def __init__(self, day):
                self.day = day

            def get_year(self):
                return self.day.year

            def get_month(self):
                return self.day.month

            def get_day_of_month(self):
                return self.day.day

        class FakeCalendar:
            def __init__(self, day):
                self.day = day
                self.handlers = {}
                self.blocked = set()
                self.next_id = 0

            def connect(self, signal, handler):
                handler_id = self.next_id
                self.next_id += 1
                self.handlers[handler_id] = handler
                return handler_id

            def handler_block(self, handler_id):
                self.blocked.add(handler_id)

            def handler_unblock(self, handler_id):
                self.blocked.discard(handler_id)

            def select_day(self, gdate):
                self.day = dt.date(gdate.get_year(), gdate.get_month(),
                                   gdate.get_day_of_month())
                for handler_id, handler in list(self.handlers.items()):
                    if handler_id not in self.blocked:
                        handler(self)

            def get_date(self):
                return FakeGDate(self.day)

        class FakeButton:
            def __init__(self):
                self.sensitive = None

            def set_sensitive(self, sensitive):
                self.sensitive = sensitive

        pick = type("FakeRangePick", (), {})()
        pick.selected_day = None
        pick.start_date = None
        pick.end_date = None
        pick.current_range = None
        pick.emitted = []
        widgets = {
            "start_calendar": FakeCalendar(dt.date(2026, 1, 10)),
            "end_calendar": FakeCalendar(dt.date(2026, 1, 20)),
            "start_selected_day": FakeButton(),
            "end_selected_day": FakeButton(),
        }
        pick.get_widget = lambda name: widgets[name]
        pick.set_calendar_day = (
            lambda name, day, emit=True:
            RangePick.set_calendar_day(pick, name, day, emit=emit))
        pick.use_selected_day = lambda name: RangePick.use_selected_day(pick, name)
        pick.on_manual_range_apply_clicked = (
            lambda button: RangePick.on_manual_range_apply_clicked(pick, button))
        pick.set_range = lambda start, end: None
        pick.emit_range = lambda range_type, start, end: pick.emitted.append(
            (range_type, start, end))
        pick._manual_apply_handlers = {
            name: widgets[name].connect(
                "day-selected",
                lambda w: RangePick.on_manual_range_apply_clicked(pick, w))
            for name in ("start_calendar", "end_calendar")
        }

        RangePick.set_selected_day(pick, None)
        self.assertFalse(widgets["start_selected_day"].sensitive)
        self.assertFalse(widgets["end_selected_day"].sensitive)
        RangePick.on_start_selected_day_clicked(pick, None)
        self.assertEqual(pick.emitted, [])

        day = dt.date(2026, 1, 15)
        RangePick.set_selected_day(pick, day)
        self.assertTrue(widgets["start_selected_day"].sensitive)
        self.assertTrue(widgets["end_selected_day"].sensitive)

        RangePick.on_start_selected_day_clicked(pick, None)
        self.assertEqual(widgets["start_calendar"].day, day)
        self.assertEqual(len(pick.emitted), 1)
        self.assertEqual(pick.emitted[-1],
                         ("manual", day, dt.date(2026, 1, 20)))

        end_day = dt.date(2026, 1, 5)
        RangePick.set_selected_day(pick, end_day)
        RangePick.on_end_selected_day_clicked(pick, None)
        self.assertEqual(widgets["end_calendar"].day, end_day)
        self.assertEqual(len(pick.emitted), 2)
        self.assertEqual(pick.emitted[-1],
                         ("manual", end_day, day))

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

        # typing and paste go through the entry's Gtk.Text delegate
        delegate = entry.get_delegate()
        self.assertIsNotNone(delegate)

        delegate.insert_text("ok", -1)
        self.assertEqual(entry.get_text(), "ok")

        delegate.insert_text("a,b", -1)
        self.assertEqual(entry.get_text(), "ok")

        entry.set_text("")
        delegate.insert_text(",", -1)
        self.assertEqual(entry.get_text(), "")

        entry.insert_text("x,y", -1)
        self.assertEqual(entry.get_text(), "")

        allow["value"] = True
        entry.set_text("legacy, value")
        self.assertEqual(entry.get_text(), "legacy, value")

    def test_collapsed_hover_never_exceeds_viewport(self):
        from hamster.overview import Totals, collapsed_hover_height

        self.assertEqual(collapsed_hover_height(70), 70)
        self.assertEqual(collapsed_hover_height(90), 90)
        self.assertEqual(collapsed_hover_height(300), 100)
        self.assertEqual(collapsed_hover_height(0), 70)

        class FakeSprite:
            height = 70

            def redraw(self):
                pass

            def animate(self, **kwargs):
                complete = kwargs.get("on_complete")
                if complete:
                    complete(self)

        class FakeTotals:
            collapsed = True

            def __init__(self, viewport):
                self.height_proxy = FakeSprite()
                self.viewport = viewport
                self.calls = []

            def _viewport_height(self):
                return self.viewport

            def change_height(self, height, **kwargs):
                self.calls.append((height, kwargs))

        # collapsed at the normal 70px viewport: hover requests no growth
        totals = FakeTotals(70)
        Totals.on_mouse_enter(totals)
        Totals.on_mouse_leave(totals)
        self.assertEqual(totals.calls, [])

        # a too-small viewport must not make leave shrink below 70px either
        totals = FakeTotals(50)
        Totals.on_mouse_enter(totals)
        Totals.on_mouse_leave(totals)
        self.assertEqual(totals.calls, [])

        # a slightly taller viewport is never exceeded by hover
        totals = FakeTotals(90)
        Totals.on_mouse_enter(totals)
        self.assertEqual(totals.calls, [(90, {"resize_paned": False})])
        totals.height_proxy.height = 90
        Totals.on_mouse_leave(totals)
        self.assertEqual(totals.calls[-1], (70, {"resize_paned": False}))

        # the original peek height still applies when the viewport allows it
        totals = FakeTotals(300)
        Totals.on_mouse_enter(totals)
        self.assertEqual(totals.calls, [(100, {"resize_paned": False})])

        # expanded-state hover behavior is unchanged
        expanded = FakeTotals(300)
        expanded.collapsed = False
        Totals.on_mouse_enter(expanded)
        Totals.on_mouse_leave(expanded)
        self.assertEqual(expanded.calls, [])

    def test_totals_paned_drag_persists(self):
        from hamster.overview import Overview, paned_stats_height

        self.assertEqual(paned_stats_height(500, 250), 249)
        self.assertEqual(paned_stats_height(500, 700), 0)

        class FakePaned:
            def __init__(self, height=500):
                self.height = height
                self.position = 0
                self._handlers = []

            def get_height(self):
                return self.height

            def get_position(self):
                return self.position

            def set_position(self, position):
                self.position = position
                for handler in list(self._handlers):
                    handler(self, None)

            def connect(self, signal, handler):
                self._handlers.append(handler)

        class FakeTotals:
            collapsed = False

        class FakeOverview:
            pass

        overview = FakeOverview()
        overview.paned = FakePaned(500)
        overview.totals = FakeTotals()
        overview._totals_syncing_position = False
        overview._totals_sync_position = None
        overview._totals_dragged_height = None
        overview.paned.connect(
            "notify::position",
            lambda paned, pspec: Overview.on_totals_position_changed(
                overview, paned, pspec))

        # user drags the expanded splitter, leaving a 249px stats viewport
        overview.paned.set_position(250)
        self.assertEqual(overview._totals_dragged_height, 249)

        # set_facts refresh keeps the dragged splitter position
        Overview.set_totals_height(overview, 400)
        self.assertEqual(overview.paned.position, 250)
        self.assertEqual(overview._totals_dragged_height, 249)

        # collapse then expand keeps the dragged expanded position
        overview.totals.collapsed = True
        Overview.set_totals_height(overview, 70)
        self.assertEqual(overview.paned.position, 429)
        overview.totals.collapsed = False
        Overview.set_totals_height(overview, 300)
        self.assertEqual(overview.paned.position, 250)

        # dragged requests still get the content-minimum clamp
        overview.paned.set_position(10)
        self.assertEqual(overview._totals_dragged_height, 489)
        Overview.set_totals_height(overview, 300)
        self.assertEqual(overview.paned.position, 120)

        # dragging while collapsed does not change the expanded preference
        overview.totals.collapsed = True
        overview.paned.set_position(300)
        self.assertEqual(overview._totals_dragged_height, 489)

        # a late allocation-driven notify at the programmatic position must
        # not latch a dragged height
        overview.totals.collapsed = False
        overview._totals_dragged_height = None
        Overview.set_totals_height(overview, 300)
        self.assertEqual(overview.paned.position, 199)
        Overview.on_totals_position_changed(overview, overview.paned, None)
        self.assertIsNone(overview._totals_dragged_height)
        Overview.set_totals_height(overview, 300)
        self.assertEqual(overview.paned.position, 199)

    def test_widget_fg_color_gtk46_fallback(self):
        from hamster.lib import graphics

        class Style:
            def get_color(self):
                return "style-color"

        class OldWidget:
            def get_style_context(self):
                return Style()

        class NewWidget:
            def get_color(self):
                return "widget-color"

            def get_style_context(self):
                raise AssertionError("style context should not be used")

        self.assertEqual(graphics.widget_fg_color(OldWidget()), "style-color")
        self.assertEqual(graphics.widget_fg_color(NewWidget()), "widget-color")

    def test_totals_instantiates(self):
        import builtins
        from hamster.overview import Totals

        added_translation = not hasattr(builtins, "_")
        if added_translation:
            builtins._ = lambda s: s
        try:
            totals = Totals()
            totals.update_colors()
        finally:
            if added_translation:
                del builtins._

        self.assertIsNotNone(totals)


if __name__ == '__main__':
    unittest.main()
