# -*- coding: utf-8 -*-

# Copyright (C) 2014 Toms Bauģis <toms.baugis at gmail.com>

# This file is part of Project Hamster.

# Project Hamster is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# Project Hamster is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with Project Hamster.  If not, see <http://www.gnu.org/licenses/>.

import sys
import bisect
import itertools
import webbrowser

from collections import defaultdict
from math import ceil

from gi.repository import GLib as glib
from gi.repository import Gtk as gtk
from gi.repository import Gdk as gdk
from gi.repository import Gio as gio
from gi.repository import GObject as gobject
from gi.repository import PangoCairo as pangocairo
from gi.repository import Pango as pango
import cairo

import hamster.client
from hamster.lib import datetime as dt
from hamster.lib import graphics
from hamster.lib import layout
from hamster import reports
from hamster.lib import stuff
from hamster import widgets

from hamster.lib.configuration import Controller


from hamster.lib.pytweener import Easing

from hamster.widgets.dates import RangePick
from hamster.widgets.facttree import FactTree


class HeaderBar(gtk.HeaderBar):
    def __init__(self):
        gtk.HeaderBar.__init__(self)
        self.set_show_title_buttons(True)

        box = gtk.Box()
        self.time_back = gtk.Button.new_from_icon_name("go-previous-symbolic")
        self.time_forth = gtk.Button.new_from_icon_name("go-next-symbolic")

        box.append(self.time_back)
        box.append(self.time_forth)
        box.add_css_class("linked")
        self.pack_start(box)

        self.range_pick = RangePick(dt.hday.today())
        self.pack_start(self.range_pick)

        self.system_button = gtk.MenuButton()
        self.system_button.set_icon_name("open-menu-symbolic")
        self.system_button.set_tooltip_markup(_("Menu"))
        self.pack_end(self.system_button)

        self.search_button = gtk.ToggleButton()
        self.search_button.set_icon_name("edit-find-symbolic")
        self.search_button.set_tooltip_markup(_("Filter activities"))
        self.pack_end(self.search_button)

        self.stop_button = gtk.Button()
        self.stop_button.set_icon_name("process-stop-symbolic")
        self.stop_button.set_tooltip_markup(_("Stop tracking (Ctrl-SPACE)"))
        self.pack_end(self.stop_button)

        self.add_activity_button = gtk.Button()
        self.add_activity_button.set_icon_name("list-add-symbolic")
        self.add_activity_button.set_tooltip_markup(_("Add activity (Insert, Ctrl-+)"))
        self.pack_end(self.add_activity_button)


        menu = gio.Menu()
        menu.append(_("Export..."), "app.hamster-export")
        menu.append(_("Tracking Settings"), "app.hamster-prefs")
        menu.append(_("Help"), "app.hamster-help")
        self.system_button.set_menu_model(menu)

        self.time_back.connect("clicked", self.on_time_back_click)
        self.time_forth.connect("clicked", self.on_time_forth_click)

    def on_time_back_click(self, button):
        self.range_pick.prev_range()

    def on_time_forth_click(self, button):
        self.range_pick.next_range()


class StackedBar(layout.Widget):
    def __init__(self, width=0, height=0, vertical=None, **kwargs):
        layout.Widget.__init__(self, **kwargs)

        #: orientation, horizontal by default
        self.vertical = vertical or False

        #: allocated width
        self.width = width

        #: allocated height
        self.height = height

        self._items = []
        self.connect("on-render", self.on_render)

        #: color scheme to use, graphics.colors.category10 by default
        self.colors = graphics.Colors.category10
        self.colors = ["#95CACF", "#A2CFB6", "#D1DEA1", "#E4C384", "#DE9F7B"]

        self._seen_keys = []


    def set_items(self, items):
        """expects a list of key, value to work with"""
        res = []
        max_value = max(sum((rec[1] for rec in items)), 1)
        for key, val in items:
            res.append((key, val, val * 1.0 / max_value))
        self._items = res


    def _take_color(self, key):
        if key in self._seen_keys:
            index = self._seen_keys.index(key)
        else:
            self._seen_keys.append(key)
            index = len(self._seen_keys) - 1
        return self.colors[index % len(self.colors)]


    def on_render(self, sprite):
        if not self._items:
            self.graphics.clear()
            return

        max_width = self.alloc_w - 1 * len(self._items)
        for i, (key, val, normalized) in enumerate(self._items):
            color = self._take_color(key)

            width = int(normalized * max_width)
            self.graphics.rectangle(0, 0, width, self.height)
            self.graphics.fill(color)
            self.graphics.translate(width + 1, 0)


class Label(object):
    """a much cheaper label that would be suitable for cellrenderer"""
    def __init__(self, x=0, y=0, color=None, use_markup=False):
        self.x = x
        self.y = y
        self.color = color
        self.use_markup = use_markup

    def _set_text(self, text):
        if self.use_markup:
            self.layout.set_markup(text)
        else:
            self.layout.set_text(text, -1)

    def _show(self, g):
        if self.color:
            g.set_color(self.color)
        pangocairo.show_layout(g.context, self.layout)

    def show(self, g, text, x=0, y=0):
        g.save_context()
        g.move_to(x or self.x, y or self.y)
        self._set_text(text)
        self._show(g)
        g.restore_context()


class HorizontalBarChart(graphics.Sprite):
    def __init__(self, **kwargs):
        graphics.Sprite.__init__(self, **kwargs)
        self.x_align = 0
        self.y_align = 0
        self.values = []

        self._label_context = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A1, 0, 0))
        self.layout = pangocairo.create_layout(self._label_context)
        self.layout.set_font_description(pango.FontDescription(graphics._font_desc))
        self.layout.set_markup("Hamster") # dummy
        # ellipsize the middle because depending on the use case,
        # the distinctive information can be either at the beginning or the end.
        self.layout.set_ellipsize(pango.EllipsizeMode.MIDDLE)
        self.layout.set_justify(True)
        self.layout.set_alignment(pango.Alignment.RIGHT)
        self.label_height = self.layout.get_pixel_size()[1]
        # should be updated by the parent
        self.label_color = gdk.RGBA()
        self.bar_color = gdk.RGBA()

        self._max = dt.timedelta(0)

    def set_values(self, values):
        """expects a list of 2-tuples"""
        self.values = values
        self.height = max(0, int(len(self.values) * self.label_height * 1.5))
        self._max = max(rec[1] for rec in values) if values else dt.timedelta(0)

    def value_at_scene_pos(self, x, y):
        """Return the (label, value) row at scene coordinates (x, y), or None."""
        if not self.visible or not self.values:
            return None
        alloc_w = getattr(self, "alloc_w", None)
        if not alloc_w:
            return None
        local_x, local_y = self.from_scene_coords(x, y)
        if not (0 <= local_x <= alloc_w):
            return None
        row_height = self.label_height * 1.5
        if row_height <= 0:
            return None
        if local_y < 0 or local_y >= len(self.values) * row_height:
            return None
        return self.values[int(local_y // row_height)]

    def _draw(self, context, opacity, matrix):
        g = graphics.Graphics(context)
        g.save_context()
        g.translate(self.x, self.y)
        # arbitrary 3/4 total width for label, 1/4 for histogram
        hist_width = self.alloc_w // 4;
        margin = 10  # pixels
        label_width = self.alloc_w - hist_width - margin
        self.layout.set_width(label_width * pango.SCALE)
        label_h = self.label_height
        bar_start_x = label_width + margin
        for i, (label, value) in enumerate(self.values):
            g.set_color(self.label_color)
            duration_str = value.format(fmt="HH:MM")
            markup_label = stuff.escape_pango(str(label))
            markup_duration = stuff.escape_pango(duration_str)
            self.layout.set_markup("{}, <i>{}</i>".format(markup_label, markup_duration))
            y = int(i * label_h * 1.5)
            g.move_to(0, y)
            pangocairo.show_layout(context, self.layout)
            if self._max > dt.timedelta(0):
                w = ceil(hist_width * value.total_seconds() /
                         self._max.total_seconds())
            else:
                w = 1
            g.rectangle(bar_start_x, y, int(w), int(label_h))
            g.fill(self.bar_color)

        g.restore_context()



class Totals(graphics.Scene):
    #: fixed vertical space around the charts (padding, totals label,
    #: stacked bar and chart container padding)
    EXPANDED_CHROME_HEIGHT = 130

    def __init__(self):
        graphics.Scene.__init__(self)
        self.set_size_request(200, 70)
        self.height_changed = None
        self.category_totals = layout.Label(overflow=pango.EllipsizeMode.END,
                                            x_align=0,
                                            expand=False)
        self.stacked_bar = StackedBar(height=25, x_align=0, expand=False)

        box = layout.VBox(padding=10, spacing=5)
        self.add_child(box)

        box.add_child(self.category_totals, self.stacked_bar)

        self.totals = {}
        self.mouse_cursor = gdk.Cursor.new_from_name("pointer")

        self.instructions_label = layout.Label(_("Click to see stats"),
                                               color=graphics.widget_fg_color(self),
                                               padding=10,
                                               expand=False)

        box.add_child(self.instructions_label)
        self.collapsed = True

        main = layout.HBox(padding_top=10)
        box.add_child(main)

        self.stub_label = layout.Label(markup="<b>Here be stats,\ntune in laters!</b>",
                                       color="#bbb",
                                       size=60)

        self.activities_chart = HorizontalBarChart()
        self.categories_chart = HorizontalBarChart()
        self.tag_chart = HorizontalBarChart()

        main.add_child(self.activities_chart, self.categories_chart, self.tag_chart)




        # for use in animation
        self.height_proxy = graphics.Sprite(x=0)
        self.height_proxy.height = 70
        self.add_child(self.height_proxy)

        self.connect("on-click", self.on_click)
        self.connect("on-mouse-over", lambda scene, sprite: self.on_mouse_enter())
        self.connect("on-mouse-out", lambda scene, sprite: self.on_mouse_leave())
        self.connect("state-flags-changed", self.on_state_flags_changed)
        self.connect("notify::css-classes", lambda *a: self.update_colors())
        self.connect("map", lambda w: self.update_colors())
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.on_query_tooltip)

    def on_query_tooltip(self, widget, x, y, keyboard_mode, tooltip):
        if self.collapsed:
            return False
        for chart in (self.activities_chart,
                      self.categories_chart,
                      self.tag_chart):
            hit = chart.value_at_scene_pos(x, y)
            if hit is not None:
                label, value = hit
                tooltip.set_text("{} ({})".format(
                    label, value.format(fmt="HH:MM")))
                return True
        return False


    def set_facts(self, facts):
        totals = defaultdict(lambda: defaultdict(dt.timedelta))
        for fact in facts:
            for key in ('category', 'activity'):
                totals[key][getattr(fact, key)] += fact.delta

            for tag in fact.tags:
                totals["tag"][tag] += fact.delta


        for key, group in totals.items():
            totals[key] = sorted(group.items(), key=lambda x: x[1], reverse=True)
        self.totals = totals

        self.activities_chart.set_values(totals['activity'])
        self.categories_chart.set_values(totals['category'])
        self.tag_chart.set_values(totals['tag'])

        self.stacked_bar.set_items([(cat, delta.total_seconds() / 60.0) for cat, delta in totals['category']])

        grand_total = sum(delta.total_seconds() / 60
                          for __, delta in totals['activity'])
        self.category_totals.markup = "<b>%s: </b>%s; " % (
            stuff.escape_pango(_("Total:")), stuff.format_duration(grand_total))
        self.category_totals.markup += ", ".join("<b>%s:</b> %s" % (stuff.escape_pango(cat), stuff.format_duration(hours)) for cat, hours in totals['category'])

        if not self.collapsed:
            target = self.expanded_height()
            if self.height_proxy.height != target:
                self.change_height(target)



    def expanded_height(self):
        """Height needed to show all rows of the tallest chart."""
        charts = (self.activities_chart, self.categories_chart, self.tag_chart)
        max_rows = max(len(chart.values) for chart in charts)
        row_height = self.activities_chart.label_height * 1.5
        return max(70, int(self.EXPANDED_CHROME_HEIGHT + max_rows * row_height))

    def on_click(self, scene, sprite, event):
        self.collapsed = not self.collapsed
        if self.collapsed:
            self.change_height(70)
            self.instructions_label.visible = True
            self.instructions_label.opacity = 0
            self.instructions_label.animate(opacity=1, easing=Easing.Expo.ease_in)
        else:
            self.change_height(self.expanded_height())
            self.instructions_label.visible = False

        self.mouse_cursor = gdk.Cursor.new_from_name("pointer") if self.collapsed else None

    def _viewport_height(self):
        parent = self.get_parent()
        if parent is not None:
            height = parent.get_height()
            if height > 0:
                return height
        return self.get_height()

    def on_mouse_enter(self, *args):
        if not self.collapsed:
            return

        # collapsed stats must never request more height than the viewport
        target = collapsed_hover_height(self._viewport_height())
        if target <= self.height_proxy.height:
            return

        def delayed_leave(sprite):
            self.change_height(target, resize_paned=False)

        self.height_proxy.animate(x=50, delay=0.5, duration=0,
                                  on_complete=delayed_leave,
                                  on_update=lambda sprite: sprite.redraw())


    def on_mouse_leave(self, *args):
        if not self.collapsed:
            return

        if self.height_proxy.height <= 70:
            return

        viewport = self._viewport_height()
        target = min(70, self.height_proxy.height)
        if viewport > 0:
            target = min(target, viewport)
        if self.height_proxy.height <= target:
            return

        def delayed_leave(sprite):
            self.change_height(target, resize_paned=False)

        self.height_proxy.animate(x=50, delay=0.5, duration=0,
                                  on_complete=delayed_leave,
                                  on_update=lambda sprite: sprite.redraw())

    def on_state_flags_changed(self, *args):
        self.update_colors()

    def change_height(self, new_height, resize_paned=True):
        self.stop_animation(self.height_proxy)
        def on_update_dummy(sprite):
            self.set_size_request(200, sprite.height)
            if resize_paned and self.height_changed:
                self.height_changed(sprite.height)

        self.animate(self.height_proxy,
                     height=new_height,
                     on_update=on_update_dummy,
                     easing=Easing.Expo.ease_out)

    def _get_fg_color(self):
        root = self.get_root()
        if root:
            return graphics.widget_fg_color(root)
        return graphics.widget_fg_color(self)

    def update_colors(self):
        color = self._get_fg_color()
        self.instructions_label.color = color
        self.category_totals.color = color
        self.activities_chart.label_color = color
        self.categories_chart.label_color = color
        self.tag_chart.label_color = color
        success, bg_color = self.get_style_context().lookup_color("theme_bg_color")
        if not success:
            bg_color = graphics.rgba(1, 1, 1, 1)
        bar_color = self.colors.mix(bg_color, color, 0.6)
        self.activities_chart.bar_color = bar_color
        self.categories_chart.bar_color = bar_color
        self.tag_chart.bar_color = bar_color


def collapsed_hover_height(viewport_height, collapsed_height=70,
                           hover_height=100):
    """Hover height request for collapsed totals, capped at the viewport."""
    viewport = int(viewport_height or 0)
    if viewport <= 0:
        return collapsed_height
    return max(0, min(hover_height, viewport))


def paned_stats_height(paned_height, position, handle_width=1):
    """Stats viewport height represented by a paned position."""
    paned_h = max(0, int(paned_height))
    handle = max(0, int(handle_width))
    return max(0, paned_h - handle - max(0, int(position)))


def totals_paned_position(paned_height, requested_height,
                          handle_width=1, min_facts=120, min_stats=70):
    """Paned position leaving the requested stats viewport height.

    Allows for the paned handle margin so the end child viewport is at
    least ``requested_height`` tall, clamped to leave ``min_facts`` for
    the facts area and never return a negative position.
    """
    paned_h = max(0, int(paned_height))
    handle = max(0, int(handle_width))
    max_stats = max(int(min_stats), paned_h - handle - int(min_facts))
    stats_h = min(max(0, int(requested_height)), max_stats)
    return max(0, paned_h - handle - stats_h)


class Overview(Controller):
    def __init__(self):
        Controller.__init__(self)

        self.prefs_dialog = None  # preferences dialog controller

        self.window.set_default_icon_name("org.gnome.Hamster.GUI")
        self.window.set_default_size(700, 500)

        self.storage = hamster.client.Storage()
        self.storage.connect("facts-changed", self.on_facts_changed)
        self.storage.connect("activities-changed", self.on_facts_changed)

        self.header_bar = HeaderBar()
        self.window.set_titlebar(self.header_bar)

        main = gtk.Box(orientation=gtk.Orientation.VERTICAL)
        self.window.set_child(main)

        self.report_chooser = None


        self.search_box = gtk.Revealer()

        space = gtk.Box()
        space.set_margin_start(5)
        space.set_margin_end(5)
        space.set_margin_top(5)
        space.set_margin_bottom(5)
        self.search_box.set_child(space)
        self.filter_entry = gtk.Entry()
        self.filter_entry.set_icon_from_icon_name(gtk.EntryIconPosition.PRIMARY,
                                                  "edit-find-symbolic")
        self.filter_entry.connect("changed", self.on_search_changed)
        self.filter_entry.connect("icon-press", self.on_search_icon_press)

        self.filter_entry.set_hexpand(True)
        space.append(self.filter_entry)
        main.append(self.search_box)


        window = gtk.ScrolledWindow()
        window.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.fact_tree = FactTree()
        self.fact_tree.connect("on-activate-row", self.on_row_activated)
        self.fact_tree.connect("on-delete-called", self.on_row_delete_called)

        window.set_child(self.fact_tree)
        window.set_vexpand(True)

        self.totals = Totals()
        self.totals_window = gtk.ScrolledWindow()
        self.totals_window.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        self.totals_window.set_child(self.totals)
        self.totals_window.set_vexpand(True)

        self.paned = gtk.Paned(orientation=gtk.Orientation.VERTICAL)
        self.paned.set_start_child(window)
        self.paned.set_end_child(self.totals_window)
        self.paned.set_resize_start_child(True)
        self.paned.set_resize_end_child(True)
        self.paned.set_shrink_start_child(True)
        self.paned.set_shrink_end_child(True)
        self.paned.set_vexpand(True)
        # default window is 500px high, collapsed totals are 70px at the bottom
        self.paned.set_position(380)
        main.append(self.paned)

        self.totals.height_changed = self.set_totals_height
        self._totals_dragged_height = None
        self._totals_syncing_position = False
        self._totals_sync_position = None
        self.paned.connect("notify::position",
                           self.on_totals_position_changed)
        self._totals_height_synced = False
        self._totals_sync_attempts = 0
        self.window.connect("map", self.on_window_map)

        # FIXME: should store and recall date_range from hamster.lib.configuration.conf
        hamster_day = dt.hday.today()
        self.header_bar.range_pick.set_range(hamster_day)
        self.header_bar.range_pick.connect("range-selected", self.on_range_selected)
        self.header_bar.range_pick.get_popover().connect("show", self.on_range_pick_show)
        self.header_bar.add_activity_button.connect("clicked", self.on_add_activity_clicked)
        self.header_bar.stop_button.connect("clicked", self.on_stop_clicked)
        self.header_bar.search_button.connect("toggled", self.on_search_toggled)

        app = gtk.Application.get_default()
        if app:
            export_action = gio.SimpleAction.new("hamster-export", None)
            export_action.connect("activate", lambda a, p: self.on_export_clicked(None))
            app.add_action(export_action)

            prefs_action = gio.SimpleAction.new("hamster-prefs", None)
            prefs_action.connect("activate", lambda a, p: self.on_prefs_clicked(None))
            app.add_action(prefs_action)

            help_action = gio.SimpleAction.new("hamster-help", None)
            help_action.connect("activate", lambda a, p: self.on_help_clicked(None))
            app.add_action(help_action)

        # Ctrl+shortcuts via ShortcutController (doesn't intercept normal typing)
        sc = gtk.ShortcutController()
        sc.set_scope(gtk.ShortcutScope.MANAGED)
        for trigger, callback in [
            ("<Control>f", lambda w, a: self.header_bar.search_button.set_active(True)),
            ("<Control>n", lambda w, a: self.start_new_fact(clone_selected=False)),
            ("<Control>r", lambda w, a: self.start_new_fact(clone_selected=True, fallback=False)),
            ("<Control>space", lambda w, a: self.storage.stop_or_restart_tracking()),
            ("<Control>plus", lambda w, a: self.start_new_fact(clone_selected=True, fallback=True)),
            ("<Control>KP_Add", lambda w, a: self.start_new_fact(clone_selected=True, fallback=True)),
            ("Escape", lambda w, a: self.close_window()),
            ("<Control>w", lambda w, a: self.close_window()),
            ("<Control>q", lambda w, a: self.close_window()),
        ]:
            sc.add_shortcut(gtk.Shortcut(
                trigger=gtk.ShortcutTrigger.parse_string(trigger),
                action=gtk.CallbackAction.new(callback),
            ))
        self.window.add_controller(sc)

        # Arrow/nav keys forwarded to fact_tree via EventControllerKey
        key_controller = gtk.EventControllerKey()
        key_controller.connect("key-pressed", self.on_key_press)
        self.window.add_controller(key_controller)

        self.facts = []
        self.find_facts()

        # update every minute (necessary if an activity is running)
        gobject.timeout_add_seconds(60, self.on_timeout)


    def on_key_press(self, controller, keyval, keycode, state):
        if not self.window.is_active():
            return False
        if self.filter_entry.has_focus():
            return False
        from hamster.lib.graphics import SceneEvent
        event = SceneEvent(keyval=keyval, keycode=keycode, state=state)
        if keyval in (gdk.KEY_Up, gdk.KEY_Down,
                      gdk.KEY_Home, gdk.KEY_End,
                      gdk.KEY_Page_Up, gdk.KEY_Page_Down,
                      gdk.KEY_Return, gdk.KEY_Delete):
            if not self.fact_tree.has_focus():
                self.fact_tree.on_key_press(self, event)
            return True
        elif keyval == gdk.KEY_Left:
            self.header_bar.time_back.emit("clicked")
            return True
        elif keyval == gdk.KEY_Right:
            self.header_bar.time_forth.emit("clicked")
            return True
        elif keyval == gdk.KEY_Insert:
            self.start_new_fact(clone_selected=True, fallback=True)
            return True
        return False

    def find_facts(self, scroll_to_top=False):
        start, end = self.header_bar.range_pick.get_range()
        search_active = self.header_bar.search_button.get_active()
        search = "" if not search_active else self.filter_entry.get_text()
        search = "%s*" % search if search else "" # search anywhere
        matches = self.storage.get_facts(start, end, search_terms=search)
        # Storage returns overlaps. Group each fact by its starting hamster day.
        self.facts = [fact for fact in matches if start <= fact.date <= end]
        self.fact_tree.set_facts(self.facts, scroll_to_top=scroll_to_top)
        self.update_range_pick_selected_day()
        self.totals.set_facts(self.facts)
        self.header_bar.stop_button.set_sensitive(
            bool(matches) and not matches[-1].end_time)

    def update_range_pick_selected_day(self):
        fact = self.fact_tree.current_fact
        day = fact.date if fact else None
        self.header_bar.range_pick.set_selected_day(day)

    def on_range_pick_show(self, popup):
        self.update_range_pick_selected_day()

    def on_range_selected(self, button, range_type, start, end):
        self.find_facts(scroll_to_top=True)

    def on_search_changed(self, entry):
        if entry.get_text():
            self.filter_entry.set_icon_from_icon_name(gtk.EntryIconPosition.SECONDARY,
                                                      "edit-clear-symbolic")
        else:
            self.filter_entry.set_icon_from_icon_name(gtk.EntryIconPosition.SECONDARY,
                                                      None)
        self.find_facts(scroll_to_top=True)

    def on_search_icon_press(self, entry, position, event):
        if position == gtk.EntryIconPosition.SECONDARY:
            self.filter_entry.set_text("")

    def on_facts_changed(self, event):
        self.find_facts()

    def on_add_activity_clicked(self, button):
        self.start_new_fact(clone_selected=True, fallback=True)

    def on_stop_clicked(self, button):
        self.storage.stop_tracking()

    def on_row_activated(self, tree, day, fact):
        self.present_fact_controller("edit", fact_id=fact.id)

    def on_row_delete_called(self, tree, fact):
        self.storage.remove_fact(fact.id)
        self.find_facts()

    def on_window_map(self, window):
        self._totals_sync_attempts = 0
        glib.timeout_add(50, self.sync_totals_height)
        return False

    def sync_totals_height(self):
        if self._totals_height_synced:
            return False
        paned_h = self.paned.get_height()
        if paned_h <= 0:
            self._totals_sync_attempts += 1
            return self._totals_sync_attempts < 100
        self._totals_height_synced = True
        proxy = getattr(self.totals, "height_proxy", None)
        height = proxy.height if proxy is not None else 70
        self.set_totals_height(height)
        return False

    def on_totals_position_changed(self, paned, pspec):
        if self._totals_syncing_position:
            return
        if self.totals.collapsed:
            return
        position = paned.get_position()
        if position == self._totals_sync_position:
            # late notify from our own set_position or allocation clamping
            return
        paned_h = paned.get_height()
        if paned_h <= 0:
            return
        self._totals_sync_position = None
        self._totals_dragged_height = paned_stats_height(paned_h, position)

    def set_totals_height(self, height):
        paned_h = self.paned.get_height()
        if paned_h <= 0:
            return
        if not self.totals.collapsed and self._totals_dragged_height is not None:
            height = self._totals_dragged_height
        position = totals_paned_position(int(paned_h), height)
        self._totals_syncing_position = True
        try:
            self.paned.set_position(position)
            self._totals_sync_position = self.paned.get_position()
        finally:
            self._totals_syncing_position = False

    def on_search_toggled(self, button):
        active = button.get_active()
        self.search_box.set_reveal_child(active)
        if active:
            self.filter_entry.grab_focus()

    def on_timeout(self):
        # make sure the date is current
        if not self.header_bar.range_pick.update_today(dt.hday.today()):
            # TODO: should update only the running FactTree row (if any), and totals
            self.find_facts()
            # otherwise find_facts was already called by emitted event
        # The timeout will stop if returning False
        return True

    def on_help_clicked(self, menu):
        uri = "help:hamster"
        try:
            gtk.show_uri(self.window, uri, gdk.CURRENT_TIME)
        except glib.Error:
            msg = sys.exc_info()[1].args[0]
            dialog = gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=gtk.MessageType.ERROR,
                buttons=gtk.ButtonsType.CLOSE,
                text=_("Failed to open {}").format(uri)
            )
            fmt = _('Error: "{}" - is a help browser installed on this computer?')
            dialog.format_secondary_text(fmt.format(msg))
            dialog.run()
            dialog.destroy()

    def on_prefs_clicked(self, menu):
        app = self.window.get_property("application")
        app.activate_action("preferences")

    def on_export_clicked(self, menu):
        if self.report_chooser:
            self.report_chooser.present()
            return

        start, end = self.header_bar.range_pick.get_range()

        def on_report_chosen(widget, format, path):
            self.report_chooser = None
            reports.simple(self.facts, start, end, format, path)

            if format == ("html"):
                webbrowser.open_new("file://%s" % path)
            else:
                try:
                    gtk.show_uri(self.window, "file://%s" % path, gdk.CURRENT_TIME)
                except:
                    pass # bug 626656 - no use in capturing this one i think

        def on_report_chooser_closed(widget):
            self.report_chooser = None

        self.report_chooser = widgets.ReportChooserDialog()
        self.report_chooser.connect("report-chosen", on_report_chosen)
        self.report_chooser.connect("report-chooser-closed", on_report_chooser_closed)
        self.report_chooser.show(start, end)

    def present_fact_controller(self, action, fact_id=0):
        if action in ("add", "clone"):
            start, _end = self.header_bar.range_pick.get_range()
            day = start
        else:
            day = None
        app = self.window.get_property("application")
        app.present_fact_controller(action, fact_id=fact_id, day=day)

    def start_new_fact(self, clone_selected=True, fallback=True):
        """Start now a new fact.
        clone_selected (bool): whether to start a clone of currently
            selected fact or to create a new fact from scratch.
        fallback (bool): if True, fall back to creating from scratch
                         in case of no selected fact.
        """
        if not clone_selected:
            self.present_fact_controller("add")
        elif self.fact_tree.current_fact:
            self.present_fact_controller("clone",
                                         fact_id=self.fact_tree.current_fact.id)
        elif fallback:
            self.present_fact_controller("add")

    def close_window(self):
        self.window.destroy()
        self.window = None
        self._gui = None
        self.emit("on-close")
