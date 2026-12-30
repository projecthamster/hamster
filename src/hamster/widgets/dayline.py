# -*- coding: utf-8 -*-

# Copyright (C) 2007-2010 Toms Bauģis <toms.baugis at gmail.com>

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

import time

from gi.repository import Gdk as gdk
from gi.repository import Gtk as gtk
from gi.repository import GObject as gobject
from gi.repository import PangoCairo as pangocairo

from hamster.lib import datetime as dt
from hamster.lib import graphics, pytweener
from hamster.lib.configuration import conf


class Selection(graphics.Sprite):
    def __init__(self, start_time = None, end_time = None):
        graphics.Sprite.__init__(self, z_order = 100)
        self.start_time, self.end_time  = None, None
        self.width, self.height = None, None
        self.fill = None # will be set to proper theme color on render
        self.fixed = False

        self.start_label = graphics.Label("", 11, "#333", visible = False)
        self.end_label = graphics.Label("", 11, "#333", visible = False)
        self.duration_label = graphics.Label("", 11, "#FFF", visible = False)

        self.add_child(self.start_label, self.end_label, self.duration_label)
        self.connect("on-render", self.on_render)


    def on_render(self, sprite):
        if not self.fill: # not ready yet
            return

        self.graphics.rectangle(0, 0, self.width, self.height)
        self.graphics.fill_preserve(self.fill, 0.3)
        self.graphics.stroke(self.fill)


        # adjust labels
        self.start_label.visible = self.start_time is not None and self.start_time != self.end_time
        if self.start_label.visible:
            self.start_label.text = self.start_time.strftime("%H:%M")
            if self.x - self.start_label.width - 5 > 0:
                self.start_label.x = -self.start_label.width - 5
            else:
                self.start_label.x = 5

            self.start_label.y = self.height + 2

        self.end_label.visible = self.end_time is not None and self.start_time != self.end_time
        if self.end_label.visible:
            self.end_label.text = self.end_time.strftime("%H:%M")
            self.end_label.x = self.width + 5
            self.end_label.y = self.height + 2



            duration = self.end_time - self.start_time
            duration = int(duration.seconds / 60)
            self.duration_label.text =  "%02d:%02d" % (duration / 60, duration % 60)

            self.duration_label.visible = self.duration_label.width < self.width
            if self.duration_label.visible:
                self.duration_label.y = (self.height - self.duration_label.height) / 2
                self.duration_label.x = (self.width - self.duration_label.width) / 2
        else:
            self.duration_label.visible = False



class DayLine(graphics.Scene):
    __gsignals__ = {
        "selection-changed": (gobject.SIGNAL_RUN_LAST, gobject.TYPE_NONE,
                              (gobject.TYPE_PYOBJECT, gobject.TYPE_PYOBJECT)),
    }

    # dragging snaps to the 15 minute marks of the timeline
    SNAP_MINUTES = 15
    # the timeline math leaves the last 15 minutes of the day unmapped
    TIMELINE_TAIL_MINUTES = 15

    def __init__(self, start_time = None):
        # only GestureDrag is needed; do not install the generic Scene
        # mouse/drag controllers
        graphics.Scene.__init__(self, interactive = False)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_focus(False)

        self.day_start = conf.day_start

        start_time = start_time or dt.datetime.now()

        self.view_time = start_time or dt.datetime.combine(start_time.date(), self.day_start)

        self.scope_hours = 24


        self.fact_bars = []
        self.categories = []

        self.connect("on-enter-frame", self.on_enter_frame)

        self.plot_area = graphics.Sprite(y=15)

        self.chosen_selection = Selection()
        self.plot_area.add_child(self.chosen_selection)

        self._dragging = False
        self._drag_start_x = None
        self._drag_anchor_time = None
        self._last_emitted_selection = None

        drag = gtk.GestureDrag()
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", self.on_drag_end)
        drag.connect("cancel", self.on_drag_cancel)
        self.add_controller(drag)

        self.date_label = graphics.Label(color=graphics.widget_fg_color(self),
                                         x=5, y=16)

        self.add_child(self.plot_area, self.date_label)


    def plot(self, date, facts, select_start, select_end = None):
        for bar in self.fact_bars:
            self.plot_area.sprites.remove(bar)

        self.fact_bars = []
        for fact in facts:
            fact_bar = graphics.Rectangle(0, 0, fill="#aaa", stroke="#aaa") # dimensions will depend on screen situation
            fact_bar.fact = fact

            if fact.category in self.categories:
                fact_bar.category = self.categories.index(fact.category)
            else:
                fact_bar.category = len(self.categories)
                self.categories.append(fact.category)

            self.plot_area.add_child(fact_bar)
            self.fact_bars.append(fact_bar)

        self.view_time = dt.datetime.combine(date, self.day_start)
        self.date_label.text = self.view_time.strftime("%b %d")

        self.chosen_selection.start_time = select_start
        self.chosen_selection.end_time = select_end

        self.chosen_selection.width = None
        self.chosen_selection.fixed = True
        self.chosen_selection.visible = True

        self.redraw()


    def _minute_pixel(self):
        """Minutes of the day represented by one horizontal pixel."""
        timeline_minutes = (self.scope_hours * 60.0
                            - self.TIMELINE_TAIL_MINUTES)
        return timeline_minutes / self.width

    def time_at_x(self, x):
        """Convert a widget x coordinate to a time on the day timeline.

        The coordinate is clamped to the visible day bounds (up to 15 minutes
        before the day end, matching the tick math) and the resulting time is
        snapped to SNAP_MINUTES.
        """
        if not self.width:
            return self.view_time
        x = max(0.0, min(float(x), float(self.width)))
        minutes = x * self._minute_pixel()
        snap = self.SNAP_MINUTES
        minutes = int(round(minutes / snap)) * snap
        max_minutes = (int(self.scope_hours * 60)
                       - self.TIMELINE_TAIL_MINUTES)
        minutes = max(0, min(minutes, max_minutes))
        return self.view_time + dt.timedelta(minutes=minutes)

    def _set_chosen_selection(self, start_time, end_time):
        self.chosen_selection.start_time = start_time
        self.chosen_selection.end_time = end_time
        self.chosen_selection.width = None
        self.chosen_selection.fixed = True
        self.chosen_selection.visible = True
        self.redraw()

    def _emit_selection(self, start_time, end_time):
        selection = (start_time, end_time)
        if selection == self._last_emitted_selection:
            return
        self._last_emitted_selection = selection
        self.emit("selection-changed", start_time, end_time)

    def on_drag_begin(self, gesture, start_x, start_y):
        if not self.width:
            return
        self._dragging = True
        self._drag_start_x = start_x
        self._drag_anchor_time = self.time_at_x(start_x)
        self._last_emitted_selection = None
        self._set_chosen_selection(self._drag_anchor_time,
                                   self._drag_anchor_time)

    def on_drag_update(self, gesture, offset_x, offset_y):
        if not self._dragging or self._drag_start_x is None:
            return
        end_time = self.time_at_x(self._drag_start_x + offset_x)
        start_time, end_time = sorted((self._drag_anchor_time, end_time))
        self._set_chosen_selection(start_time, end_time)
        self._emit_selection(start_time, end_time)

    def on_drag_end(self, gesture, offset_x, offset_y):
        if not self._dragging or self._drag_start_x is None:
            return
        end_time = self.time_at_x(self._drag_start_x + offset_x)
        start_time, end_time = sorted((self._drag_anchor_time, end_time))
        self._set_chosen_selection(start_time, end_time)
        self._dragging = False
        self._drag_start_x = None
        self._drag_anchor_time = None
        self._emit_selection(start_time, end_time)
        self._last_emitted_selection = None

    def on_drag_cancel(self, gesture, sequence):
        self._dragging = False
        self._drag_start_x = None
        self._drag_anchor_time = None
        self._last_emitted_selection = None

    def on_enter_frame(self, scene, context):
        g = graphics.Graphics(context)

        self.plot_area.height = self.height - 30


        if not self.width:
            return
        vertical = min(self.plot_area.height / 5, 7)
        minute_pixel = (self.scope_hours * 60.0 - 15) / self.width

        g.set_line_style(width=1)
        g.translate(0.5, 0.5)


        style = self.get_style_context()
        colors = {
            "normal": graphics.widget_fg_color(self),
            "selected": graphics.widget_fg_color(self),
        }
        success, c = style.lookup_color("theme_bg_color")
        colors["normal_bg"] = c if success else graphics.rgba(1, 1, 1, 1)
        success, c = style.lookup_color("theme_selected_bg_color")
        colors["selected_bg"] = c if success else graphics.rgba(0.2, 0.4, 0.8, 1)

        bottom = self.plot_area.y + self.plot_area.height

        for bar in self.fact_bars:
            bar.y = vertical * bar.category + 5
            bar.height = vertical

            bar_start_time = bar.fact.start_time - self.view_time
            minutes = bar_start_time.seconds / 60 + bar_start_time.days * self.scope_hours  * 60

            bar.x = round(minutes / minute_pixel) + 0.5
            bar.width = round((bar.fact.delta).seconds / 60 / minute_pixel)


        if self.chosen_selection.start_time and self.chosen_selection.width is None:
            # we have time but no pixels
            minutes = round((self.chosen_selection.start_time - self.view_time).seconds / 60 / minute_pixel) + 0.5
            self.chosen_selection.x = minutes
            if self.chosen_selection.end_time:
                self.chosen_selection.width = round((self.chosen_selection.end_time - self.chosen_selection.start_time).seconds / 60 / minute_pixel)
            else:
                self.chosen_selection.width = 0
            self.chosen_selection.height = self.chosen_selection.parent.height

            # use the oportunity to set proper colors too
            self.chosen_selection.fill = colors['selected_bg']
            self.chosen_selection.duration_label.color = colors['selected']




        #time scale
        g.set_color("#000")

        background = colors["normal_bg"]
        text = colors["normal"]

        tick_color = g.colors.contrast(background, 80)

        layout = g.create_layout(size = 10)
        for i in range(self.scope_hours * 60):
            time = (self.view_time + dt.timedelta(minutes=i))

            g.set_color(tick_color)
            if time.minute == 0:
                g.move_to(round(i / minute_pixel), bottom - 15)
                g.line_to(round(i / minute_pixel), bottom)
                g.stroke()
            elif time.minute % 15 == 0:
                g.move_to(round(i / minute_pixel), bottom - 5)
                g.line_to(round(i / minute_pixel), bottom)
                g.stroke()



            if time.minute == 0 and time.hour % 4 == 0:
                if time.hour == 0:
                    g.move_to(round(i / minute_pixel), self.plot_area.y)
                    g.line_to(round(i / minute_pixel), bottom)
                    label_minutes = time.strftime("%b %d")
                else:
                    label_minutes = time.strftime("%H<small><sup>%M</sup></small>")

                g.set_color(text)
                layout.set_markup(label_minutes)

                g.move_to(round(i / minute_pixel) + 2, 0)
                pangocairo.show_layout(context, layout)

        #current time
        if self.view_time < dt.datetime.now() < self.view_time + dt.timedelta(hours = self.scope_hours):
            minutes = round((dt.datetime.now() - self.view_time).seconds / 60 / minute_pixel)
            g.rectangle(minutes, 0, self.width, self.height)
            g.fill(colors['normal_bg'], 0.7)

            g.move_to(minutes, self.plot_area.y)
            g.line_to(minutes, bottom)
            g.stroke("#f00", 0.4)
