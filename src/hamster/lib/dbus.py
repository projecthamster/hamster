import dbus

from dbus.mainloop.glib import DBusGMainLoop as DBusMainLoop
from json import dumps, loads
from calendar import timegm
import time
from hamster.lib import datetime as dt
from hamster.lib.fact import Fact


"""D-Bus communication utilities."""

# file layout: functions sorted in alphabetical order,
# not taking into account the "to_" and "from_" prefixes.
# So back and forth conversions are close to one another.


# dates
# Integer timestamps are local wall-clock time encoded as if it were UTC
# (timegm(local_naive.timetuple())), not Unix time; 0 means now.

def from_dbus_date(dbus_date):
    """Convert D-Bus date (local wall-clock time encoded as if UTC) to date."""
    return dt.datetime.fromtimestamp(
        dbus_date, tz=dt.timezone.utc).date() if dbus_date else None


def to_dbus_date(date):
    """Convert date to D-Bus date (local wall-clock time encoded as if UTC)."""
    return timegm(date.timetuple()) if date else 0


# facts

def from_dbus_fact_json(dbus_fact):
    """Convert D-Bus JSON to Fact."""
    d = loads(dbus_fact)
    range_d = d['range']
    # should use pdt.datetime.fromisoformat,
    # but that appears only in python3.7, nevermind
    start_s = range_d['start']
    end_s = range_d['end']
    range = dt.Range(start=dt.datetime.parse(start_s) if start_s else None,
                     end=dt.datetime.parse(end_s) if end_s else None)
    d['range'] = range
    return Fact(**d)


def to_dbus_fact_json(fact):
    """Convert Fact to D-Bus JSON (str)."""
    d = {}
    keys = ('activity', 'category', 'description', 'tags', 'id', 'activity_id')
    for key in keys:
        d[key] = getattr(fact, key)
    # isoformat(timespec="minutes") appears only in python3.6, nevermind
    # and fromisoformat is not available anyway, so let's talk hamster
    start = str(fact.range.start) if fact.range.start else None
    end = str(fact.range.end) if fact.range.end else None
    d['range'] = {'start': start, 'end': end}
    return dumps(d)


# Range

def from_dbus_range(dbus_range):
    """Convert from D-Bus string to dt.Range."""
    range, __ = dt.Range.parse(dbus_range, position="exact")
    return range


def to_dbus_range(range):
    """Convert dt.Range to D-Bus string."""

    # no default_day, to always output in the same format
    return range.format(default_day=None)


# services

GUI_BUS_NAME = "org.gnome.Hamster.GUI"
STORAGE_BUS_NAME = "org.gnome.Hamster"
WINDOW_SERVER_BUS_NAME = "org.gnome.Hamster.WindowServer"


def quit_running_instances(timeout=5, bus=None):
    """Ask the running Hamster GUI and background services to quit.

    Only contacts bus names that currently have an owner, so absent
    services are not D-Bus-activated. Return a sorted list of bus names
    still owned after timeout seconds (empty on success or if none were
    running).
    """
    if bus is None:
        bus = dbus.SessionBus()

    targets = (
        (GUI_BUS_NAME, "/org/gnome/Hamster/GUI", "gui"),
        (STORAGE_BUS_NAME, "/org/gnome/Hamster", "storage"),
        (WINDOW_SERVER_BUS_NAME, "/org/gnome/Hamster/WindowServer", "window"),
    )

    asked = []
    for name, path, kind in targets:
        if not bus.name_has_owner(name):
            continue
        asked.append(name)
        try:
            obj = bus.get_object(name, path)
            if kind == "gui":
                obj.Activate(
                    "quit",
                    dbus.Array([], signature="v"),
                    dbus.Dictionary({}, signature="sv"),
                    dbus_interface="org.gtk.Actions",
                )
            else:
                # Both background services expose Quit on this interface.
                obj.Quit(dbus_interface=STORAGE_BUS_NAME)
        except dbus.DBusException:
            # Keep asking the other targets to quit.
            pass

    if not asked:
        return []

    deadline = time.monotonic() + timeout
    while True:
        remaining = [name for name in asked if bus.name_has_owner(name)]
        if not remaining:
            return []
        if time.monotonic() >= deadline:
            return sorted(remaining)
        time.sleep(0.1)


# Legacy functions:

"""
old dbus_fact signature (types matching the to_dbus_fact output)
    i  id
    i  start_time
    i  end_time
    s  description
    s  activity name
    i  activity id
    s  category name
    as List of fact tags
    i  date
    i  delta
"""
fact_signature = '(iiissisasii)'


def from_dbus_fact(dbus_fact):
    """Unpack the struct into a proper dict.

    Legacy: to besuperceded by from_dbus_fact_json at some point.
    """
    return Fact(activity=dbus_fact[4],
                start_time=dt.datetime.fromtimestamp(dbus_fact[1], tz=dt.timezone.utc).replace(tzinfo=None),
                end_time=dt.datetime.fromtimestamp(dbus_fact[2], tz=dt.timezone.utc).replace(tzinfo=None) if dbus_fact[2] else None,
                description=dbus_fact[3],
                activity_id=dbus_fact[5],
                category=dbus_fact[6],
                tags=dbus_fact[7],
                id=dbus_fact[0]
                )


def to_dbus_fact(fact):
    """Perform Fact conversion to D-Bus.

    Return the corresponding dbus structure, with supported data types.
    Legacy: to besuperceded by to_dbus_fact_json at some point.
    """
    return (fact.id or 0,
            timegm(fact.start_time.timetuple()),
            timegm(fact.end_time.timetuple()) if fact.end_time else 0,
            fact.description or '',
            fact.activity or '',
            fact.activity_id or 0,
            fact.category or '',
            dbus.Array(fact.tags, signature = 's'),
            to_dbus_date(fact.date),
            fact.delta.days * 24 * 60 * 60 + fact.delta.seconds)
