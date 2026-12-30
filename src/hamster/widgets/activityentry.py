# - coding: utf-8 -

# Copyright (C) 2008-2009 Toms Bauģis <toms.baugis at gmail.com>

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

import logging
logger = logging.getLogger(__name__)   # noqa: E402

import cairo

from gi.repository import Gdk as gdk
from gi.repository import GLib as glib
from gi.repository import Gtk as gtk
from gi.repository import GObject as gobject
from gi.repository import PangoCairo as pangocairo
from gi.repository import Pango as pango
from collections import defaultdict

from hamster import client
from hamster.lib import datetime as dt
from hamster.lib import stuff
from hamster.lib import graphics
from hamster.lib.fact import Fact


# note: Still experimenting in this module.
#       Code redundancy to be removed later.

# Magic string (DEL NUL DEL NUL) that we put at the end of text, so that we can
# use the parser to canonicalize input, while preserving potentially significant
# trailing whitespace and special chars.
# Those trailing characters are likely incomplete user input and should be included in
# the search text. Without this sentinel, the parser would drop them.
# For example, we want `act @` to become `act@` instead of `act`.
EXTRACT_SEARCH_SENTINEL = "\x7f\0\x7f\0"


def extract_search(text):
    """Return a canonicalized version of text that we can search against the database,
    or None if we can't search"""
    plain = Fact.parse(text)
    if not (plain.activity or plain.category or plain.tags or plain.description):
        # Only time/whitespace so far. Return early because adding the sentinel would
        # make us search for the time range as an activity name.
        return ""
    fact = Fact.parse(text + EXTRACT_SEARCH_SENTINEL)
    search = fact.activity
    if fact.category:
        search += "@%s" % fact.category
    if fact.description.endswith(EXTRACT_SEARCH_SENTINEL):
        if len(fact.description) > len(EXTRACT_SEARCH_SENTINEL):
            # Disable autocompletion in the middle of typing a description, since
            # descriptions aren't populated in the suggestion list.
            return None
        else:
            # However, allow autocomplete for "activity@Category,", which parses as an
            # empty description but could be the start of tags.
            # Preserve whether the user already typed a space, so the autocomplete
            # includes a space iff the user hasn't already typed one.
            if text.endswith(" "):
                return search + ", "
            else:
                return search + ","
    if fact.tags:
        search += ", #%s" % (" #".join(fact.tags))

    if search.endswith(EXTRACT_SEARCH_SENTINEL):
        return search[: -len(EXTRACT_SEARCH_SENTINEL)]
    # The parser is very lenient, so almost anything in the input will make it into the
    # parsed representation. An exception is tag input between a `,` and a `#`. Such
    # text is discarded. Give up on search/autocomplete in that case.
    # If you `return search` here, then test_complete_finished_tag will break.
    return None

def guard_commas(entry, allow_commas):
    """Block insertions that add commas to entry unless allowed.

    A Python handler cannot be connected to GtkEditable's "insert-text"
    signal: its in/out position argument is declared as a pointer by GTK
    but as an int in the GIR data.  PyGObject then calls
    g_value_get_int() on a pointer GValue and GLib logs
    "g_value_get_int: assertion 'G_VALUE_HOLDS_INT (value)' failed" for
    every insertion, including programmatic Gtk.Entry.set_text() calls.

    Instead watch "changed" and undo changes that increase the number of
    commas, restoring the previous text and cursor position.  The undo
    is deferred to an idle callback because editing the entry from
    inside "changed" during a key press or paste would call
    Gtk.Text.set_text() while GTK is still inside a user action, which
    logs "Cannot begin irreversible action while in user action".
    Legacy values set with allow_commas() enabled are kept, and commas
    can still be deleted while editing them.

    Returns the handler id of the connected "changed" handler.
    """
    state = {"text": entry.get_text(), "source": 0}

    def restore():
        state["source"] = 0
        if allow_commas() or entry.get_text() == state["text"]:
            return glib.SOURCE_REMOVE
        entry.handler_block(handler_id)
        try:
            entry.set_text(state["text"])
            entry.set_position(state["cursor"])
        finally:
            entry.handler_unblock(handler_id)
        return glib.SOURCE_REMOVE

    def on_changed(entry):
        text = entry.get_text()
        previous = state["text"]
        if allow_commas() or text.count(",") <= previous.count(","):
            if state["source"]:
                glib.source_remove(state["source"])
                state["source"] = 0
            state["text"] = text
            return
        if state["source"]:
            return

        # Restore the cursor to where the inserted text began (the
        # length of the common prefix).
        cursor = 0
        limit = min(len(previous), len(text))
        while cursor < limit and previous[cursor] == text[cursor]:
            cursor += 1
        state["cursor"] = cursor
        state["source"] = glib.idle_add(restore)

    handler_id = entry.connect("changed", on_changed)
    return handler_id


class DataRow(object):
    """want to split out visible label, description, activity data
      and activity data with time (full_data)"""
    def __init__(self, label, data=None, full_data=None, description=None):
        self.label = label
        self.data = data or label
        self.full_data = full_data or data or label
        self.description = description or ""

class Label(object):
    """a much cheaper label that would be suitable for cellrenderer"""
    def __init__(self, x=0, y=0):
        self.x, self.y = x, y
        self._label_context = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A1, 0, 0))
        self.layout = pangocairo.create_layout(self._label_context)
        self.layout.set_font_description(pango.FontDescription(graphics._font_desc))
        self.layout.set_markup("Hamster") # dummy
        self.height = self.layout.get_pixel_size()[1]

    def show(self, g, text, color=None):
        g.move_to(self.x, self.y)

        self.layout.set_markup(text)
        g.save_context()
        if color:
            g.set_color(color)
        pangocairo.show_layout(g.context, self.layout)
        g.restore_context()


class CompleteTree(graphics.Scene):
    """
    ASCII Art

    | Icon | Activity - description |

    """

    __gsignals__ = {
        # enter or double-click, passes in current day and fact
        'on-select-row': (gobject.SIGNAL_RUN_LAST, gobject.TYPE_NONE, (gobject.TYPE_PYOBJECT,)),
    }


    def __init__(self):
        graphics.Scene.__init__(self, style_class="view")

        self.set_can_focus(False)

        self.row_positions = []

        self.current_row = None
        self.rows = []

        self.style = self.get_style_context()

        self.label = Label(x=5, y=3)
        self.row_height = self.label.height + 10

        self.connect("on-key-press", self.on_key_press)
        self.connect("on-enter-frame", self.on_enter_frame)
        self.connect("on-mouse-move", self.on_mouse_move)
        self.connect("on-mouse-down", self.on_mouse_down)

    def _get_mouse_row(self, event):
        hover_row = None
        for row, y in zip(self.rows, self.row_positions):
            if y <= event.y <= (y + self.row_height):
                hover_row = row
                break
        return hover_row

    def on_mouse_move(self, scene, event):
        row = self._get_mouse_row(event)
        if row:
            self.current_row = row
            self.redraw()

    def on_mouse_down(self, scene, event):
        row = self._get_mouse_row(event)
        if row:
            self.set_current_row(self.rows.index(row))

    def on_key_press(self, scene, event):
        if event.keyval == gdk.KEY_Up:
            idx = self.rows.index(self.current_row) if self.current_row else 1
            self.set_current_row(idx - 1)

        elif event.keyval == gdk.KEY_Down:
            idx = self.rows.index(self.current_row) if self.current_row else -1
            self.set_current_row(idx + 1)

    def set_current_row(self, idx):
        idx = max(0, min(len(self.rows) - 1, idx))
        row = self.rows[idx]
        self.current_row = row
        self.redraw()
        self.emit("on-select-row", row)

    def set_rows(self, rows):
        self.current_row = None
        self.rows = rows
        self.set_row_positions()

    def set_row_positions(self):
        """creates a list of row positions for simpler manipulation"""
        self.row_positions = [i * self.row_height for i in range(len(self.rows))]
        self.set_size_request(0, self.row_positions[-1] + self.row_height if self.row_positions else 0)

    def on_enter_frame(self, scene, context):
        if not self.height:
            return

        colors = {
            "normal": self.style.get_color(),
            "selected": self.style.get_color(),
        }
        success, c = self.style.lookup_color("theme_bg_color")
        colors["normal_bg"] = c if success else graphics.rgba(1, 1, 1, 1)
        success, c = self.style.lookup_color("theme_selected_bg_color")
        colors["selected_bg"] = c if success else graphics.rgba(0.2, 0.4, 0.8, 1)

        g = graphics.Graphics(context)
        g.set_line_style(1)
        g.translate(0.5, 0.5)


        for row, y in zip(self.rows, self.row_positions):
            g.save_context()
            g.translate(0, y)

            color, bg = colors["normal"], colors["normal_bg"]
            if row == self.current_row:
                color, bg = colors["selected"], colors["selected_bg"]
                g.fill_area(0, 0, self.width, self.row_height, bg)

            label = row.label
            if row.description:
                description_color = graphics.Colors.mix(bg, color, 0.75)
                description_color_str = graphics.Colors.hex(description_color)

                label = '{}  <span color="{}">[{}]</span>'.format(label,
                                                                  description_color_str,
                                                                  row.description)

            self.label.show(g, label, color=color)

            g.restore_context()



class CmdLineEntry(gtk.Entry):
    def __init__(self, *, parent=None, **kwargs):
        gtk.Entry.__init__(self, **kwargs)
        if parent:
            parent.append(self)

        # default day for times without date
        self.default_day = None

        # to be set by the caller, if editing an existing fact
        self.original_fact = None

        self.popup = gtk.Popover()
        self.popup.set_autohide(False)
        self.popup.set_parent(self)

        box = gtk.Frame()
        self.popup.set_child(box)

        self.complete_tree = CompleteTree()
        self.tree_checker = self.complete_tree.connect("on-select-row", self.on_tree_select_row)
        self.complete_tree.connect("on-click", self.on_tree_click)
        box.set_child(self.complete_tree)

        self.storage = client.Storage()
        self.load_suggestions()
        self.ignore_stroke = False

        self.set_icon_from_icon_name(gtk.EntryIconPosition.SECONDARY, "go-down-symbolic")

        self.checker = self.connect("changed", self.on_changed)

        key_ctrl = gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed_gtk4)
        self.add_controller(key_ctrl)

        # Replace focus-out-event with EventControllerFocus
        focus_ctrl = gtk.EventControllerFocus()
        focus_ctrl.connect("leave", self._on_focus_out_gtk4)
        self.add_controller(focus_ctrl)

        self.connect("icon-press", self.on_icon_press)



    def on_changed(self, entry):
        text = self.get_text()

        with self.complete_tree.handler_block(self.tree_checker):
            self.show_suggestions(text)

        if self.ignore_stroke:
            self.ignore_stroke = False
            return

        def complete():
            text, suffix = self.complete_first()
            if suffix:
                #self.ignore_stroke = True
                with self.handler_block(self.checker):
                    self.update_entry("%s%s" % (text, suffix))
                    self.select_region(len(text), -1)
        gobject.timeout_add(0, complete)

    def _on_key_pressed_gtk4(self, controller, keyval, keycode, state):
        from hamster.lib.graphics import SceneEvent
        event = SceneEvent(keyval=keyval, keycode=keycode, state=state)
        return self.on_key_press(self, event)

    def _on_focus_out_gtk4(self, controller):
        self.popup.popdown()

    def on_icon_press(self, entry, icon):
        if self.popup.get_visible():
            self.popup.popdown()
        else:
            self.grab_focus()
            self.show_suggestions(self.get_text())

    def on_key_press(self, entry, event=None):
        if event.keyval in (gdk.KEY_BackSpace, gdk.KEY_Delete):
            self.ignore_stroke = True

        elif event.keyval in (gdk.KEY_Return, gdk.KEY_KP_Enter, gdk.KEY_Escape):
            self.popup.popdown()
            self.set_position(-1)

        elif event.keyval in (gdk.KEY_Up, gdk.KEY_Down):
            if not self.popup.get_visible():
                self.show_suggestions(self.get_text())
            self.complete_tree.on_key_press(self, event)
            return True

    def on_tree_click(self, entry, tree, event):
        self.popup.popdown()

    def on_tree_select_row(self, tree, row):
        with self.handler_block(self.checker):
            label = row.full_data
            self.update_entry(label)
            self.set_position(-1)


    def load_suggestions(self):
        self.todays_facts = self.storage.get_todays_facts()

        # list of facts of last month
        now = dt.datetime.now()
        last_month = self.storage.get_facts(now - dt.timedelta(days=30), now)

        # naive recency and frequency rank
        # score is as simple as you get 30-days_ago points for each occurence
        suggestions = defaultdict(int)
        for fact in last_month:
            days = 30 - (now - dt.datetime.combine(fact.date, dt.time())).total_seconds() / 60 / 60 / 24
            label = fact.activity
            if fact.category:
                label += "@%s" % fact.category

            suggestions[label] += days

            if fact.tags:
                label += ", #%s" % (" #".join(fact.tags))
                suggestions[label] += days

        for rec in self.storage.get_activities():
            label = rec["name"]
            if rec["category"]:
                label += "@%s" % rec["category"]
            suggestions[label] += 0

        # list of (label, score), higher scores first
        self.suggestions = sorted(suggestions.items(), key=lambda x: x[1], reverse=True)

    def complete_first(self):
        text = self.get_text()
        fact = Fact.parse(text)
        search = extract_search(text)
        if search is None or not self.complete_tree.rows or not fact.activity:
            return text, None

        label = self.complete_tree.rows[0].data
        if label.startswith(search):
            return text, label[len(search):]

        return text, None


    def update_entry(self, text):
        self.set_text(text or "")


    def update_suggestions(self, text=""):
        """
            * from previous activity | set time | minutes ago | start now
            * to ongoing | set time

            * activity
            * [@category]
            * #tags, #tags, #tags

            * we will leave description for later

            all our magic is space separated, strictly, start-end can be just dash

            phases:

            [start_time] | [-end_time] | activity | [@category] | [#tag]
        """

        res = []

        fact = Fact.parse(text)
        now = dt.datetime.now()

        search = extract_search(text)

        matches = []
        if search is not None:
            for match, score in self.suggestions:
                if search in match:
                    if match.startswith(search):
                        score += 10**8 # boost beginnings
                    matches.append((match, score))

        # need to limit these guys, sorry
        matches = sorted(matches, key=lambda x: x[1], reverse=True)[:7]

        for match, score in matches:
            label = (fact.start_time or now).strftime("%H:%M")
            if fact.end_time:
                label += fact.end_time.strftime("-%H:%M")

            markup_label = label + " " + (stuff.escape_pango(match).replace(search, "<b>%s</b>" % search) if search else match)
            label += " " + match

            res.append(DataRow(markup_label, match, label))

        # list of tuples (description, variant)
        variants = []

        variant_fact = None
        if fact.end_time is None:
            description = "stop now"
            variant_fact = fact.copy()
            variant_fact.end_time = now
        elif self.todays_facts and fact == self.todays_facts[-1]:
            # that one is too dangerous, except for the last entry
            description = "keep up"
            # Do not use Fact(..., end_time=None): it would be a no-op
            variant_fact = fact.copy()
            variant_fact.end_time = None

        if variant_fact:
            variant_fact.description = None
            variant = variant_fact.serialized(default_day=self.default_day)
            variants.append((description, variant))

        if fact.start_time is None:
            description = "start now"
            variant = now.strftime("%H:%M ")
            variants.append((description, variant))

            prev_fact = self.todays_facts[-1] if self.todays_facts else None
            if prev_fact and prev_fact.end_time:
                since = (now - prev_fact.end_time).format()
                description = "from previous activity, %s ago" % since
                variant = prev_fact.end_time.strftime("%H:%M ")
                variants.append((description, variant))

            description = "start activity -n minutes ago (1 or 3 digits allowed)"
            variant = "-"
            variants.append((description, variant))

        text = text.strip()
        if text:
            description = "clear"
            variant = ""
            variants.append((description, variant))

        for (description, variant) in variants:
            res.append(DataRow(variant, description=description))

        self.complete_tree.set_rows(res)


    def show_suggestions(self, text):
        if not self.get_native():
            return

        self.update_suggestions(text)

        entry_alloc = self.get_allocation()
        tree_w, tree_h = self.complete_tree.get_size_request()
        # Set minimum size for popover content
        self.complete_tree.set_size_request(entry_alloc.width, tree_h)

        self.popup.popup()


class _AutocompleteEntry():
    """Entry with Popover-based autocomplete (replaces GTK3 EntryCompletion)."""

    def __init__(self, widget=None, **kwds):
        self.widget = widget or gtk.Entry(**kwds)
        self._allow_commas = False
        self._commas_handler = guard_commas(
            self.widget, lambda: self._allow_commas)
        self._storage = client.Storage()

        self._popup = gtk.Popover()
        self._popup.set_autohide(False)
        self._popup.set_parent(self.widget)
        sw = gtk.ScrolledWindow()
        sw.set_policy(gtk.PolicyType.NEVER, gtk.PolicyType.AUTOMATIC)
        sw.set_max_content_height(200)
        sw.set_propagate_natural_height(True)
        self._listbox = gtk.ListBox()
        self._listbox.set_selection_mode(gtk.SelectionMode.SINGLE)
        self._listbox.connect("row-activated", self._on_row_activated)
        sw.set_child(self._listbox)
        self._popup.set_child(sw)

        self.widget.set_icon_from_icon_name(
            gtk.EntryIconPosition.SECONDARY, "pan-down-symbolic")
        self._changed_handler = self.widget.connect("changed", self._on_changed)
        self.widget.connect("icon-press", self._on_icon_press)

        key_ctrl = gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key_press)
        self.widget.add_controller(key_ctrl)

        focus_ctrl = gtk.EventControllerFocus()
        focus_ctrl.connect("leave", lambda c: self._popup.popdown())
        self.widget.add_controller(focus_ctrl)

    def set_text(self, text):
        """Set entry text, including programmatic legacy comma values."""
        self._allow_commas = True
        try:
            self.widget.set_text(text)
        finally:
            self._allow_commas = False

    def _get_suggestions(self):
        return []

    def _suggestion_label(self, item):
        return str(item)

    def _on_select(self, text):
        with self.widget.handler_block(self._changed_handler):
            self.set_text(text)
            self.widget.set_position(-1)
        self.widget.emit("changed")

    def _update_listbox(self, text):
        while child := self._listbox.get_first_child():
            self._listbox.remove(child)
        text_lower = text.lower().strip()
        for item in self._get_suggestions():
            label = self._suggestion_label(item)
            if text_lower and text_lower not in label.lower():
                continue
            row = gtk.ListBoxRow()
            row._value = label
            row.set_child(gtk.Label(label=label, xalign=0))
            self._listbox.append(row)

    def _show_suggestions(self):
        self._update_listbox(self.widget.get_text())
        if self._listbox.get_first_child():
            entry_alloc = self.widget.get_allocation()
            self._listbox.set_size_request(entry_alloc.width, -1)
            self._popup.popup()
        else:
            self._popup.popdown()

    def _on_changed(self, entry):
        if self.widget.has_focus():
            self._show_suggestions()

    def _on_icon_press(self, entry, icon):
        if icon == gtk.EntryIconPosition.SECONDARY:
            if self._popup.get_visible():
                self._popup.popdown()
            else:
                self.widget.grab_focus()
                self._show_suggestions()
        elif icon == gtk.EntryIconPosition.PRIMARY:
            self.widget.grab_focus()
            with self.widget.handler_block(self._changed_handler):
                self.widget.set_text("")
            self.widget.emit("changed")

    def _on_key_press(self, controller, keyval, keycode, state):
        if keyval in (gdk.KEY_Escape, gdk.KEY_Return, gdk.KEY_KP_Enter):
            self._popup.popdown()
            return False
        if keyval in (gdk.KEY_Up, gdk.KEY_Down) and self._popup.get_visible():
            row = self._listbox.get_selected_row()
            if keyval == gdk.KEY_Down:
                next_row = row.get_next_sibling() if row else self._listbox.get_first_child()
            else:
                next_row = row.get_prev_sibling() if row else None
            if next_row:
                self._listbox.select_row(next_row)
                self._on_select(next_row._value)
            return True
        return False

    def _on_row_activated(self, listbox, row):
        self._on_select(row._value)
        self._popup.popdown()

    def __getattr__(self, name):
        return getattr(self.widget, name)


class ActivityEntry(_AutocompleteEntry):
    def __init__(self, widget=None, category_widget=None, **kwds):
        super().__init__(widget=widget, **kwds)
        self.category_widget = category_widget

    def _get_suggestions(self):
        return self._storage.get_activities()

    def _suggestion_label(self, item):
        return item['name']


class CategoryEntry(_AutocompleteEntry):
    def __init__(self, widget=None, **kwds):
        super().__init__(widget=widget, **kwds)

    def _get_suggestions(self):
        return self._storage.get_categories()

    def _suggestion_label(self, item):
        return item['name']
