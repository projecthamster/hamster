"""Tests for fact search in the database storage.

These tests use a temporary database file and do not need GTK.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "../src")))

from hamster.lib import datetime as dt
from hamster.lib.fact import Fact
from hamster.storage.db import Storage


DAY_START = dt.datetime(2024, 1, 15, 0, 0)
DAY_END = dt.datetime(2024, 1, 16, 0, 0)
FACT_START = dt.datetime(2024, 1, 15, 10, 0)
FACT_END = dt.datetime(2024, 1, 15, 11, 0)


class StorageSearchTestCase(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="hamster-search-")
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self._storages = []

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

    def insert_fact(self, storage, fact_id, name, description=""):
        storage.execute(
            """INSERT INTO activities (id, name, search_name, category_id)
                    VALUES (?, ?, ?, -1)""",
            (fact_id, name, name.lower()),
        )
        storage.execute(
            """INSERT INTO facts (id, activity_id, start_time, end_time,
                                  description)
                    VALUES (?, ?, ?, ?, ?)""",
            (fact_id, fact_id, FACT_START, FACT_END, description),
        )

    def insert_issue_facts(self, storage):
        self.insert_fact(storage, 93, "my_task-103")
        self.insert_fact(storage, 103, "my_task-104")
        self.insert_fact(storage, 94, "mt_yask-103")

    def search_ids(self, storage, terms):
        facts = storage.get_facts(DAY_START, DAY_END, search_terms=terms)
        return {fact.id for fact in facts}

    def test_search_does_not_match_fact_id(self):
        storage = self.open_storage()
        self.insert_issue_facts(storage)

        self.assertEqual(self.search_ids(storage, "103*"), {93, 94})
        self.assertEqual(self.search_ids(storage, "103"), {93, 94})
        # Searching for a fact id that is not part of any field finds nothing.
        self.assertEqual(self.search_ids(storage, "93*"), set())

    def test_not_prefix_excludes_matches(self):
        storage = self.open_storage()
        self.insert_issue_facts(storage)

        self.assertEqual(self.search_ids(storage, "not 103*"), {103})
        self.assertEqual(self.search_ids(storage, "not my_task*"), {94})

    def test_prefix_and_other_indexed_fields(self):
        storage = self.open_storage()
        self.insert_issue_facts(storage)

        self.assertEqual(self.search_ids(storage, "my_task*"), {93, 103})
        self.assertEqual(self.search_ids(storage, "mt_yask*"), {94})

        storage.add_fact(Fact(
            activity="indexed_activity",
            category="indexed_category",
            description="needle_in_description",
            tags=["needle_tag"],
            start_time=dt.datetime(2024, 1, 15, 12, 0),
            end_time=dt.datetime(2024, 1, 15, 13, 0),
        ))
        self.assertEqual(len(self.search_ids(storage, "indexed_category*")), 1)
        self.assertEqual(len(self.search_ids(storage, "needle_in_description*")), 1)
        self.assertEqual(len(self.search_ids(storage, "needle_tag*")), 1)

    def test_hyphenated_prefix(self):
        storage = self.open_storage()
        self.insert_issue_facts(storage)

        # A quoted phrase is portable across SQLite builds; outside quotes,
        # builds without SQLITE_ENABLE_FTS3_PARENTHESIS treat "-" as NOT.
        self.assertEqual(self.search_ids(storage, '"my_task-104*"'), {103})
        self.assertEqual(self.search_ids(storage, '"my_task-103*"'), {93})
        self.assertEqual(self.search_ids(storage, 'not "my_task-104*"'), {93, 94})

    def test_index_uses_rowid_and_follows_edits(self):
        storage = self.open_storage()
        self.insert_issue_facts(storage)
        self.assertEqual(self.search_ids(storage, "my_task*"), {93, 103})

        columns = [row["name"] for row in
                   storage.fetchall("PRAGMA table_info(fact_index)")]
        self.assertEqual(columns, ["name", "category", "description", "tag"])
        self.assertEqual(
            {row["rowid"] for row in storage.fetchall(
                "SELECT rowid FROM fact_index")}, {93, 103, 94})

        # Updating a fact replaces it (new id); the stale index row goes away
        # and the new one is rebuilt on the next search.
        fact = [f for f in storage.get_facts(DAY_START, DAY_END)
                if f.id == 103][0]
        fact.description = "edited_marker"
        new_id = storage.update_fact(103, fact)
        self.assertNotEqual(new_id, 103)
        self.assertEqual(self.search_ids(storage, "edited_marker*"), {new_id})
        self.assertEqual(self.search_ids(storage, "my_task*"), {93, new_id})
        self.assertNotIn(103, {row["rowid"] for row in storage.fetchall(
            "SELECT rowid FROM fact_index")})

        storage.remove_fact(93)
        self.assertEqual(self.search_ids(storage, "my_task*"), {new_id})
        self.assertEqual(
            storage.fetchone("SELECT count(*) AS count FROM fact_index")["count"], 2)

    def create_old_fts3_db(self):
        template = os.path.realpath(os.path.join(
            os.path.dirname(__file__), "../data/hamster.db"))
        db_path = os.path.join(self.tmpdir, "hamster.db")
        shutil.copyfile(template, db_path)

        con = sqlite3.connect(db_path)
        try:
            self.assertEqual(con.execute("SELECT version FROM version").fetchone()[0], 9)
            schema = con.execute(
                "SELECT sql FROM sqlite_master WHERE name = 'fact_index'"
            ).fetchone()[0]
            self.assertIn("fts3", schema)

            rows = [
                (93, "my_task-103"),
                (103, "my_task-104"),
                (94, "mt_yask-103"),
            ]
            for fact_id, name in rows:
                con.execute(
                    """INSERT INTO activities (id, name, search_name, category_id)
                            VALUES (?, ?, ?, -1)""",
                    (fact_id, name, name.lower()),
                )
                con.execute(
                    """INSERT INTO facts (id, activity_id, start_time, end_time,
                                          description)
                            VALUES (?, ?, ?, ?, ?)""",
                    (fact_id, fact_id,
                     "2024-01-15 10:00:00", "2024-01-15 11:00:00", ""),
                )
                con.execute(
                    """INSERT INTO fact_index (id, name, category, description, tag)
                            VALUES (?, ?, ?, ?, ?)""",
                    (fact_id, name, "", "", ""),
                )
            con.commit()

            # The old schema indexes the id column, so the bug is reproducible.
            old_matches = {row[0] for row in con.execute(
                "SELECT id FROM fact_index WHERE fact_index MATCH '103*'")}
            self.assertEqual(old_matches, {93, 103, 94})
        finally:
            con.close()

    def test_upgrade_from_fts3_schema(self):
        self.create_old_fts3_db()

        storage = self.open_storage()
        self.assertEqual(
            storage.fetchone("SELECT version FROM version")["version"], 10)
        new_schema = storage.fetchone(
            "SELECT sql FROM sqlite_master WHERE name = 'fact_index'")["sql"]
        self.assertIn("fts3", new_schema.lower())
        self.assertNotIn("id", [row["name"] for row in
                                storage.fetchall("PRAGMA table_info(fact_index)")])
        self.assertEqual(
            storage.fetchone("SELECT count(*) AS count FROM fact_index")["count"], 0)

        # First search after the upgrade rebuilds the index correctly.
        self.assertEqual(self.search_ids(storage, "103*"), {93, 94})
        self.assertEqual(self.search_ids(storage, '"my_task-104*"'), {103})
        self.assertEqual(self.search_ids(storage, "not 103*"), {103})
        self.assertEqual(
            storage.fetchone("SELECT count(*) AS count FROM fact_index")["count"], 3)
        self.assertEqual(
            storage.fetchone("SELECT count(*) AS count FROM facts")["count"], 3)


if __name__ == "__main__":
    unittest.main()
