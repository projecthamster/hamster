# - coding: utf-8 -

# Copyright (C) 2008-2009, 2014 Toms Bauģis <toms.baugis at gmail.com>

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

from gi.repository import GObject as gobject
from gi.repository import Gtk as gtk
from gi.repository import Pango as pango

import calendar
import re

from hamster.lib import datetime as dt
from hamster.lib import stuff
from hamster.lib.configuration import load_ui_file


class Calendar():
    """Python date interface to a Gtk.Calendar.

    widget (Gtk.Calendar):
        the associated Gtk widget.
    expander (Gtk.expander):
        An optional expander which contains the widget.
        The expander label displays the date.
    """
    def __init__(self, widget, expander=None):
        self.widget = widget
        self.expander = expander
        self.widget.connect("day-selected", self.on_date_changed)

    @property
    def date(self):
        """Selected day, as datetime.date."""
        gdate = self.widget.get_date()
        return dt.date(year=gdate.get_year(),
                       month=gdate.get_month(),
                       day=gdate.get_day_of_month())

    @date.setter
    def date(self, value):
        if value is None:
            return
        from gi.repository import GLib
        gdate = GLib.DateTime.new_local(value.year, value.month, value.day,
                                        0, 0, 0)
        self.widget.select_day(gdate)

    def on_date_changed(self, widget):
        if self.expander:
            if self.date:
                self.expander.set_label(self.date.strftime("%A %Y-%m-%d"))
            else:
                self.expander.set_label("")

    def __getattr__(self, name):
        return getattr(self.widget, name)


class RangePick(gtk.MenuButton):
    """ a text entry widget with calendar popup"""
    __gsignals__ = {
        # day|week|month|manual, start, end
        'range-selected': (gobject.SIGNAL_RUN_LAST, gobject.TYPE_NONE, (gobject.TYPE_PYOBJECT, gobject.TYPE_PYOBJECT, gobject.TYPE_PYOBJECT)),
    }


    def __init__(self, today):
        gtk.ToggleButton.__init__(self)

        self._ui = load_ui_file("date_range.ui")

        popup = self.get_widget("range_popup")
        popup.connect("show", self.on_show)
        self.set_popover(popup)

        self.today = today

        hbox = gtk.Box(orientation=gtk.Orientation.HORIZONTAL)
        hbox.set_spacing(3)
        self.label = gtk.Label()
        hbox.append(self.label)
        hbox.append(gtk.Image.new_from_icon_name("pan-down-symbolic"))
        self.set_child(hbox)

        self.start_date, self.end_date = None, None
        self.current_range = None
        self.selected_day = None

        self.get_widget("day").connect("clicked", self.on_day_clicked)
        self.get_widget("week").connect("clicked", self.on_week_clicked)
        self.get_widget("month").connect("clicked", self.on_month_clicked)
        self._manual_apply_handlers = {
            name: self.get_widget(name).connect("day-selected", self.on_manual_range_apply_clicked)
            for name in ("start_calendar", "end_calendar")
        }
        self.get_widget("manual_range_apply").connect("clicked", self.on_manual_range_apply_clicked)
        self.get_widget("start_selected_day").connect("clicked", self.on_start_selected_day_clicked)
        self.get_widget("end_selected_day").connect("clicked", self.on_end_selected_day_clicked)
        self.set_selected_day(None)

    def set_selected_day(self, day):
        """Set the day selected in the overview for the range start/end buttons."""
        self.selected_day = day
        for name in ("start_selected_day", "end_selected_day"):
            self.get_widget(name).set_sensitive(day is not None)

    def set_range(self, start_date, end_date=None):
        end_date = end_date or start_date
        self.start_date, self.end_date = start_date, end_date
        self.label.set_markup('<b>%s</b>' % stuff.format_range(start_date, end_date))

    def get_range(self):
        return self.start_date, self.end_date

    def emit_range(self, range, start, end):
        self.set_range(start, end)
        self.emit("range-selected", range, start, end)
        self.set_active(False)


    def prev_range(self):
        start, end = self.start_date, self.end_date

        if self.current_range == "day":
            start, end = start - dt.timedelta(1), end - dt.timedelta(1)
        elif self.current_range == "week":
            start, end = start - dt.timedelta(7), end - dt.timedelta(7)
        elif self.current_range == "month":
            end = start - dt.timedelta(1)
            first_weekday, days_in_month = calendar.monthrange(end.year, end.month)
            start = end - dt.timedelta(days_in_month - 1)
        else:
            # manual range - just jump to the next window
            days =  (end - start) + dt.timedelta(days = 1)
            start = start - days
            end = end - days
        self.emit_range(self.current_range, start, end)


    def next_range(self):
        start, end = self.start_date, self.end_date

        if self.current_range == "day":
            start, end = start + dt.timedelta(1), end + dt.timedelta(1)
        elif self.current_range == "week":
            start, end = start + dt.timedelta(7), end + dt.timedelta(7)
        elif self.current_range == "month":
            start = end + dt.timedelta(1)
            first_weekday, days_in_month = calendar.monthrange(start.year, start.month)
            end = start + dt.timedelta(days_in_month - 1)
        else:
            # manual range - just jump to the next window
            days =  (end - start) + dt.timedelta(days = 1)
            start = start + days
            end = end + days

        self.emit_range(self.current_range, start, end)


    def update_today(self, today):
        if today == self.today:
            return False  # unchanged

        if self.current_range == "day" or self.start_date == self.end_date:
            old_start = old_end = self.today
            new_start = new_end = today
        elif self.current_range == "week":
            old_start, old_end = stuff.week(self.today)
            new_start, new_end = stuff.week(today)
        elif self.current_range == "month":
            old_start, old_end = stuff.month(self.today)
            new_start, new_end = stuff.month(today)
        else:
            old_start, old_end = self.start_date, self.end_date
            if self.today < old_start or self.today > old_end:
                self.today = today
                return False
            new_start = old_start + (today - self.today)
            new_end = old_end + (today - self.today)

        # now we can already set it
        self.today = today

        if (old_start, old_end) == (new_start, new_end):
            # current range unchanged
            return False

        if (self.start_date, self.end_date) != (old_start, old_end):
            return False  # not a current range was selected

        self.emit_range(self.current_range, new_start, new_end)
        return True



    def get_widget(self, name):
        """ skip one variable (huh) """
        return self._ui.get_object(name)


    def set_calendar_day(self, calendar_name, day, emit=True):
        """Select day in calendar. When emit is False, day-selected does not
        trigger the manual range apply."""
        from gi.repository import GLib
        calendar = self.get_widget(calendar_name)
        handler_id = self._manual_apply_handlers[calendar_name]
        if not emit:
            calendar.handler_block(handler_id)
        try:
            calendar.select_day(GLib.DateTime.new_local(
                day.year, day.month, day.day, 0, 0, 0))
        finally:
            if not emit:
                calendar.handler_unblock(handler_id)

    def on_show(self, user_data):
        self.get_widget("day_preview").set_text(stuff.format_range(self.today, self.today))
        self.get_widget("week_preview").set_text(stuff.format_range(*stuff.week(self.today)))
        self.get_widget("month_preview").set_text(stuff.format_range(*stuff.month(self.today)))

        self.set_calendar_day("start_calendar", self.start_date, emit=False)
        self.set_calendar_day("end_calendar", self.end_date, emit=False)

        self.get_widget("day").grab_focus()


    def on_day_clicked(self, button):
        self.current_range = "day"
        self.emit_range("day", self.today, self.today)

    def on_week_clicked(self, button):
        self.current_range = "week"
        self.start_date, self.end_date = stuff.week(self.today)
        self.emit_range("week", self.start_date, self.end_date)

    def on_month_clicked(self, button):
        self.current_range = "month"
        self.start_date, self.end_date = stuff.month(self.today)
        self.emit_range("month", self.start_date, self.end_date)

    def on_start_selected_day_clicked(self, button):
        self.use_selected_day("start_calendar")

    def on_end_selected_day_clicked(self, button):
        self.use_selected_day("end_calendar")

    def use_selected_day(self, calendar_name):
        if self.selected_day is None:
            return
        self.set_calendar_day(calendar_name, self.selected_day, emit=False)
        self.on_manual_range_apply_clicked(None)

    def on_manual_range_apply_clicked(self, button):
        self.current_range = "manual"
        gdate = self.get_widget("start_calendar").get_date()
        self.start_date = dt.date(gdate.get_year(), gdate.get_month(), gdate.get_day_of_month())

        gdate = self.get_widget("end_calendar").get_date()
        self.end_date = dt.date(gdate.get_year(), gdate.get_month(), gdate.get_day_of_month())

        # make sure we always have a valid range
        if self.end_date < self.start_date:
            self.start_date, self.end_date = self.end_date, self.start_date

        self.emit_range("manual", self.start_date, self.end_date)
