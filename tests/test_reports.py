import sys, os.path
# a convoluted line to add hamster module to absolute path
sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "../src")))

import base64
import json
import re
import tempfile
import unittest

from hamster.lib import datetime as dt
from hamster.lib.configuration import runtime
from hamster.lib.fact import Fact
from hamster.lib.i18n import setup_i18n
from hamster import reports

setup_i18n()


class TestHTMLReport(unittest.TestCase):

    def test_self_contained_and_safe(self):
        start = dt.date(2020, 1, 15)
        end = dt.date(2020, 1, 16)
        facts = [
            Fact(activity="<b>x</b></script>", category="cat",
                 tags=["tag1", "tag2"], description="desc",
                 start=dt.datetime(2020, 1, 15, 9, 0),
                 end=dt.datetime(2020, 1, 15, 10, 0)),
            Fact(activity="work", category="other", tags=["tag1"],
                 start=dt.datetime(2020, 1, 15, 10, 0),
                 end=dt.datetime(2020, 1, 15, 10, 30)),
            Fact(activity="play", category="fun", tags=[],
                 start=dt.datetime(2020, 1, 16, 11, 0),
                 end=dt.datetime(2020, 1, 16, 12, 0)),
        ]

        old_home_data_dir = runtime.home_data_dir
        with tempfile.TemporaryDirectory() as tmpdir:
            runtime.home_data_dir = os.path.join(tmpdir, "empty")
            os.mkdir(runtime.home_data_dir)
            report_path = os.path.join(tmpdir, "report.html")
            try:
                reports.simple(facts, start, end, "html", report_path)
                with open(report_path, "r") as f:
                    html = f.read()
            finally:
                runtime.home_data_dir = old_home_data_dir

        self.assertNotIn("googleapis", html.lower())
        self.assertNotIn("jquery", html.lower())
        self.assertEqual(html.count("</script>"), html.count("<script"))
        self.assertNotIn("<b>x</b></script>", html)
        for placeholder in ("$facts", "$date_facts", "$start_date", "$end_date"):
            self.assertNotIn(placeholder, html)

        self.assertNotIn("file://", html)
        match = re.search(r'href="data:text/html;charset=utf-8;base64,([A-Za-z0-9+/=]+)"', html)
        self.assertIsNotNone(match)
        with open(os.path.join(runtime.data_dir, "report_template.html"), "r") as f:
            self.assertEqual(base64.b64decode(match.group(1)).decode("utf-8"), f.read())


class TestJSONReport(unittest.TestCase):

    def _facts(self):
        return [
            Fact(activity="work", category="cat",
                 tags=["tag1", "tag2"], description="desc",
                 start=dt.datetime(2020, 1, 15, 9, 0),
                 end=dt.datetime(2020, 1, 15, 10, 0)),
            Fact(activity="play", category=None, tags=[],
                 start=dt.datetime(2020, 1, 15, 10, 30)),
        ]

    def test_json_output(self):
        start = dt.date(2020, 1, 15)
        end = dt.date(2020, 1, 16)
        with tempfile.TemporaryDirectory() as tmpdir:
            report_path = os.path.join(tmpdir, "report.json")
            reports.simple(self._facts(), start, end, "json", report_path)
            with open(report_path, "r") as f:
                raw = f.read()

        self.assertTrue(raw.endswith("\n"))
        data = json.loads(raw)
        self.assertEqual(len(data), 2)

        first = data[0]
        self.assertEqual(first["name"], "work")
        self.assertEqual(first["start_time"], "2020-01-15T09:00:00")
        self.assertEqual(first["end_time"], "2020-01-15T10:00:00")
        self.assertEqual(first["duration_minutes"], 60)
        self.assertEqual(first["category"], "cat")
        self.assertEqual(first["description"], "desc")
        self.assertEqual(first["tags"], ["tag1", "tag2"])

        ongoing = data[1]
        self.assertEqual(ongoing["name"], "play")
        self.assertEqual(ongoing["start_time"], "2020-01-15T10:30:00")
        self.assertIsNone(ongoing["end_time"])
        self.assertEqual(ongoing["category"], _("Unsorted"))
        self.assertEqual(ongoing["description"], "")
        self.assertEqual(ongoing["tags"], [])


class TestTSVDispatch(unittest.TestCase):

    def test_tsv_is_not_html(self):
        start = dt.date(2020, 1, 15)
        end = dt.date(2020, 1, 16)
        facts = [
            Fact(activity="work", category="cat", tags=["tag1"],
                 description="desc",
                 start=dt.datetime(2020, 1, 15, 9, 0),
                 end=dt.datetime(2020, 1, 15, 10, 0)),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            report_path = os.path.join(tmpdir, "report.tsv")
            reports.simple(facts, start, end, "tsv", report_path)
            with open(report_path, "r") as f:
                raw = f.read()

        self.assertNotIn("<html", raw.lower())
        self.assertNotIn("<!doctype", raw.lower())
        lines = raw.splitlines()
        self.assertEqual(
            lines[0].split("\t"),
            ["activity", "start time", "end time", "duration minutes",
             "category", "description", "tags"],
        )
        self.assertEqual(
            lines[1].split("\t"),
            ["work", "2020-01-15 09:00", "2020-01-15 10:00",
             "60.0", "cat", "desc", "tag1"],
        )


if __name__ == "__main__":
    unittest.main()
