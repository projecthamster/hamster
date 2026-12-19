import sys, os.path
# a convoluted line to add hamster module to absolute path
sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "../src")))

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


if __name__ == "__main__":
    unittest.main()
