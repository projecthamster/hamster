"""Tests for resume and continue tracking in the database storage.

These tests use a temporary database file and do not need GTK.
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "../src")))

from hamster.lib import datetime as dt
from hamster.lib.fact import Fact
from hamster.storage.db import Storage


NOW = dt.datetime(2024, 1, 15, 12, 0)
FACT_START = dt.datetime(2024, 1, 15, 10, 0)
FACT_END = dt.datetime(2024, 1, 15, 11, 0)


class ResumeContinueTestCase(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="hamster-resume-")
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self._storages = []
        patcher = patch.object(dt.datetime, "now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for storage in self._storages:
            con = storage.con
            if con is not None:
                con.close()
        self._storages = []

    def open_storage(self):
        storage = Storage(database_dir=self.tmpdir)
        self._storages.append(storage)
        return storage

    def add_ended_fact(self, storage):
        return storage.add_fact(Fact(
            activity="work",
            category="cat",
            description="some description",
            tags=["tag1", "tag2"],
            start_time=FACT_START,
            end_time=FACT_END,
        ))

    def add_ongoing_fact(self, storage):
        return storage.add_fact(Fact(
            activity="work",
            category="cat",
            description="some description",
            tags=["tag1", "tag2"],
            start_time=FACT_END,
            end_time=None,
        ))

    def test_resume_creates_new_ongoing_fact_from_now(self):
        storage = self.open_storage()
        original_id = self.add_ended_fact(storage)

        new_id = storage.resume_tracking()

        self.assertGreater(new_id, 0)
        self.assertNotEqual(new_id, original_id)

        new_fact = storage.get_fact(new_id)
        original_fact = storage.get_fact(original_id)
        self.assertEqual(new_fact.activity, "work")
        self.assertEqual(new_fact.category, "cat")
        self.assertEqual(new_fact.description, "some description")
        self.assertEqual(new_fact.tags, ["tag1", "tag2"])
        self.assertEqual(new_fact.start_time, NOW)
        self.assertIsNone(new_fact.end_time)
        # The original ended fact remains untouched.
        self.assertEqual(original_fact.start_time, FACT_START)
        self.assertEqual(original_fact.end_time, FACT_END)

    def test_resume_no_gap_starts_at_previous_end_time(self):
        storage = self.open_storage()
        self.add_ended_fact(storage)

        new_id = storage.resume_tracking(no_gap=True)

        self.assertGreater(new_id, 0)
        new_fact = storage.get_fact(new_id)
        self.assertEqual(new_fact.start_time, FACT_END)
        self.assertIsNone(new_fact.end_time)

    def test_resume_without_facts_returns_zero(self):
        storage = self.open_storage()

        self.assertEqual(storage.resume_tracking(), 0)
        self.assertEqual(len(storage.get_todays_facts()), 0)

    def test_resume_with_ongoing_fact_returns_zero(self):
        storage = self.open_storage()
        self.add_ended_fact(storage)
        self.add_ongoing_fact(storage)
        facts = storage.get_todays_facts()
        self.assertEqual(len(facts), 2)
        self.assertIsNone(facts[-1].end_time)
        count_before = len(facts)

        self.assertEqual(storage.resume_tracking(), 0)
        after_facts = storage.get_todays_facts()
        self.assertEqual(len(after_facts), count_before)
        self.assertEqual(
            [fact.id for fact in after_facts],
            [fact.id for fact in facts],
        )

    def test_continue_clears_end_time_of_latest_fact(self):
        storage = self.open_storage()
        fact_id = self.add_ended_fact(storage)

        result = storage.continue_tracking()
        facts = storage.get_todays_facts()

        self.assertEqual(result, fact_id)
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0].id, fact_id)
        self.assertEqual(facts[0].start_time, FACT_START)
        self.assertIsNone(facts[0].end_time)

    def test_continue_without_facts_returns_zero(self):
        storage = self.open_storage()

        self.assertEqual(storage.continue_tracking(), 0)
        self.assertEqual(len(storage.get_todays_facts()), 0)

    def test_stop_or_restart_restart_emits_single_facts_changed(self):
        storage = self.open_storage()
        original_id = self.add_ended_fact(storage)

        with patch.object(storage, "facts_changed") as facts_changed:
            storage.stop_or_restart_tracking()

        self.assertEqual(facts_changed.call_count, 1)
        facts = storage.get_todays_facts()
        self.assertEqual(len(facts), 2)
        last_fact = facts[-1]
        original_fact = storage.get_fact(original_id)
        self.assertGreater(last_fact.id, original_id)
        self.assertEqual(last_fact.start_time, NOW)
        self.assertIsNone(last_fact.end_time)
        self.assertEqual(original_fact.end_time, FACT_END)

    def test_stop_or_restart_stop_emits_single_facts_changed(self):
        storage = self.open_storage()
        fact_id = self.add_ongoing_fact(storage)

        with patch.object(storage, "facts_changed") as facts_changed:
            storage.stop_or_restart_tracking()

        self.assertEqual(facts_changed.call_count, 1)
        facts = storage.get_todays_facts()
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0].id, fact_id)
        self.assertEqual(facts[0].end_time, NOW)

    def test_stop_or_restart_without_facts_emits_no_signal(self):
        storage = self.open_storage()

        with patch.object(storage, "facts_changed") as facts_changed:
            storage.stop_or_restart_tracking()

        self.assertEqual(facts_changed.call_count, 0)
        self.assertEqual(len(storage.get_todays_facts()), 0)

    def test_continue_with_ongoing_fact_returns_zero(self):
        storage = self.open_storage()
        self.add_ended_fact(storage)
        self.add_ongoing_fact(storage)
        facts = storage.get_todays_facts()
        self.assertEqual(len(facts), 2)
        self.assertIsNone(facts[-1].end_time)
        count_before = len(facts)

        self.assertEqual(storage.continue_tracking(), 0)
        after_facts = storage.get_todays_facts()
        self.assertEqual(len(after_facts), count_before)
        self.assertEqual(
            [fact.id for fact in after_facts],
            [fact.id for fact in facts],
        )


if __name__ == "__main__":
    unittest.main()
