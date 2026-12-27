# - coding: utf-8 -

# Copyright (C) 2008-2010, 2014 Toms Bauģis <toms.baugis at gmail.com>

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


# some widgets that repeat all over the place
# cells, columns, trees and other

import logging
logger = logging.getLogger(__name__)   # noqa: E402

from gi.repository import Gtk as gtk
from gi.repository import Pango as pango

from itertools import groupby
import calendar
import time
import re
import locale
import shutil
import subprocess

from hamster.lib import datetime as dt


# for pre-v3.0 backward compatibility
hamster_now = dt.datetime.now
hamster_today = dt.hday.today
hamsterday_time_to_datetime = dt.datetime.from_day_time


def datetime_to_hamsterday(civil_date_time):
    """Return the hamster day corresponding to a given civil datetime.

    Deprecated: use civil_date_time.hday() instead

    The hamster day start is taken into account.
    """

    return civil_date_time.hday()


def hamster_round(time):
    """Round time or datetime.

    Deprecated: hamster.lib/datetime.time or datetime are already rounded.
    """
    if time is None:
        return None
    else:
        return time.replace(second=0, microsecond=0)


def format_duration(minutes, human = True):
    """formats duration in a human readable format.
    accepts either minutes or timedelta

    Deprecated: use timedelta.format() instead.
    """

    minutes = duration_minutes(minutes)

    if not minutes:
        if human:
            return ""
        else:
            return "00:00"

    if minutes < 0:
        # format_duration did not work for negative values anyway
        # return a warning
        return "NEGATIVE"

    hours = minutes / 60
    minutes = minutes % 60
    formatted_duration = ""

    if human:
        if minutes % 60 == 0:
            # duration in round hours
            formatted_duration += ("%dh") % (hours)
        elif hours == 0:
            # duration less than hour
            formatted_duration += ("%dmin") % (minutes % 60.0)
        else:
            # x hours, y minutes
            formatted_duration += ("%dh %dmin") % (hours, minutes % 60)
    else:
        formatted_duration += "%02d:%02d" % (hours, minutes)


    return formatted_duration


def format_range(start_date, end_date):
    dates_dict = dateDict(start_date, "start_")
    dates_dict.update(dateDict(end_date, "end_"))

    if start_date == end_date:
        # label of date range if looking on single day
        # date format for overview label when only single day is visible
        # Using python datetime formatting syntax. See:
        # http://docs.python.org/library/time.html#time.strftime
        title = start_date.strftime(("%B %d, %Y"))
    elif start_date.year != end_date.year:
        # label of date range if start and end years don't match
        # letter after prefixes (start_, end_) is the one of
        # standard python date formatting ones- you can use all of them
        # see http://docs.python.org/library/time.html#time.strftime
        title = ("%(start_B)s %(start_d)s, %(start_Y)s – %(end_B)s %(end_d)s, %(end_Y)s") % dates_dict
    elif start_date.month != end_date.month:
        # label of date range if start and end month do not match
        # letter after prefixes (start_, end_) is the one of
        # standard python date formatting ones- you can use all of them
        # see http://docs.python.org/library/time.html#time.strftime
        title = ("%(start_B)s %(start_d)s – %(end_B)s %(end_d)s, %(end_Y)s") % dates_dict
    else:
        # label of date range for interval in same month
        # letter after prefixes (start_, end_) is the one of
        # standard python date formatting ones- you can use all of them
        # see http://docs.python.org/library/time.html#time.strftime
        title = ("%(start_B)s %(start_d)s – %(end_d)s, %(end_Y)s") % dates_dict

    return title



def week(view_date):
    # aligns start and end date to week
    start_date = view_date - dt.timedelta(view_date.weekday() + 1)
    start_date = start_date + dt.timedelta(locale_first_weekday())
    end_date = start_date + dt.timedelta(6)
    return start_date, end_date

def month(view_date):
    # aligns start and end date to month
    start_date = view_date - dt.timedelta(view_date.day - 1) #set to beginning of month
    first_weekday, days_in_month = calendar.monthrange(view_date.year, view_date.month)
    end_date = start_date + dt.timedelta(days_in_month - 1)
    return start_date, end_date


def duration_minutes(duration):
    """Returns minutes from duration, otherwise we keep bashing in same math.
    Deprecated, use dt.timedelta.total_minutes instead.
    """
    if isinstance(duration, dt.timedelta):
        return duration.total_seconds() / 60
    elif isinstance(duration, (int, float)):
        return duration
    elif isinstance(duration, list):
        res = dt.timedelta()
        for entry in duration:
            res += entry
        return duration_minutes(res)
    else:
        raise NotImplementedError("received {}".format(type(duration)))


def zero_hour(date):
    return dt.datetime.combine(date.date(), dt.time(0,0))

# it seems that python or something has bug of sorts, that breaks stuff for
# japanese locale, so we have this locale from and to ut8 magic in some places
# see bug 562298
def locale_from_utf8(utf8_str):
    try:
        retval = str (utf8_str, "utf-8").encode(locale.getpreferredencoding())
    except:
        retval = utf8_str
    return retval

def locale_to_utf8(locale_str):
    try:
        retval = str (locale_str, locale.getpreferredencoding()).encode("utf-8")
    except:
        retval = locale_str
    return retval

def _parse_locale_first_weekday(output):
    """Parse glibc's `locale first_weekday week-1stday` output.

    Return the first weekday as an integer, Sunday == 0 (same numbering as
    strftime("%w")), or None if the output cannot be parsed.
    """
    lines = output.splitlines()
    if len(lines) < 2:
        return None

    try:
        week_offset = int(lines[0].strip())
        week_start = dt.date(*time.strptime(lines[1].strip(), "%Y%m%d")[:3])
        if not 1 <= week_offset <= 7:
            return None
        beginning = week_start + dt.timedelta(week_offset - 1)
        return int(beginning.strftime("%w"))
    except (ValueError, OverflowError):
        return None


def locale_first_weekday():
    """Return first weekday of the week for the current locale.

    The value uses the same numbering as strftime("%w"):
    Sunday == 0, Monday == 1, ..., Saturday == 6.

    Falls back to Monday when the locale cannot be queried, for instance
    when the `locale` utility is missing or does not support the
    glibc-specific keywords (as is the case with musl).
    """
    first_weekday = 1  # by default settle on monday

    locale_cmd = shutil.which("locale")
    if not locale_cmd:
        logger.debug("locale utility not found, defaulting to Monday")
        return first_weekday

    try:
        result = subprocess.run(
            [locale_cmd, "first_weekday", "week-1stday"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as err:
        logger.debug("Failed to run locale utility: %s", err)
        return first_weekday

    if result.returncode != 0:
        logger.debug("locale utility could not report first weekday: %s",
                     (result.stderr or "").strip())
        return first_weekday

    parsed = _parse_locale_first_weekday(result.stdout)
    if parsed is None:
        logger.debug("Could not parse first weekday from locale output: %r",
                     result.stdout)
        return first_weekday

    return parsed


def totals(iter, keyfunc, sumfunc):
    """groups items by field described in keyfunc and counts totals using value
       from sumfunc
    """
    data = sorted(iter, key=keyfunc)
    res = {}

    for k, group in groupby(data, keyfunc):
        res[k] = sum([sumfunc(entry) for entry in group])

    return res


def dateDict(date, prefix = ""):
    """converts date into dictionary, having prefix for all the keys"""
    res = {}

    res[prefix+"a"] = date.strftime("%a")
    res[prefix+"A"] = date.strftime("%A")
    res[prefix+"b"] = date.strftime("%b")
    res[prefix+"B"] = date.strftime("%B")
    res[prefix+"c"] = date.strftime("%c")
    res[prefix+"d"] = date.strftime("%d")
    res[prefix+"H"] = date.strftime("%H")
    res[prefix+"I"] = date.strftime("%I")
    res[prefix+"j"] = date.strftime("%j")
    res[prefix+"m"] = date.strftime("%m")
    res[prefix+"M"] = date.strftime("%M")
    res[prefix+"p"] = date.strftime("%p")
    res[prefix+"S"] = date.strftime("%S")
    res[prefix+"U"] = date.strftime("%U")
    res[prefix+"w"] = date.strftime("%w")
    res[prefix+"W"] = date.strftime("%W")
    res[prefix+"x"] = date.strftime("%x")
    res[prefix+"X"] = date.strftime("%X")
    res[prefix+"y"] = date.strftime("%y")
    res[prefix+"Y"] = date.strftime("%Y")
    res[prefix+"Z"] = date.strftime("%Z")

    for i, value in res.items():
        res[i] = locale_to_utf8(value)

    return res

def escape_pango(text):
    if not text:
        return text

    text = text.replace ("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    return text
