import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hamster.lib import datetime as dt
from hamster.lib.fact import Fact
from hamster.widgets.activityentry import CmdLineEntry, extract_search


class TestActivityEntry(unittest.TestCase):
    def test_extract_search_without_activity(self):
        self.assertEqual(extract_search("   "), "")
        self.assertEqual(extract_search("  09:00 - 10:00  "), "")
        self.assertEqual(extract_search("  09:00 - 10:00"), "")
        self.assertEqual(extract_search("-5"), "")

    def complete(self, text, suggestions):
        mock_entry = SimpleNamespace(
            get_text=lambda: text,
            complete_tree=SimpleNamespace(
                rows=[SimpleNamespace(data=suggestion) for suggestion in suggestions]
            ),
        )
        text2, completion = CmdLineEntry.complete_first(mock_entry)
        self.assertEqual(text, text2)
        return completion

    def test_complete_exact_match(self):
        test_cases = [
            "activity",
            "activity@category",
            "activity@category, #tag",
        ]
        for case in test_cases:
            self.assertEqual(
                self.complete(case, [case]),
                "",
            )
        self.assertEqual(
            self.complete(
                "activity@category, description, #tag", ["activity@category, #tag"]
            ),
            "",
        )

    def test_complete_activity(self):
        self.assertEqual(
            self.complete("act", ["activity"]),
            "ivity",
        )
        self.assertEqual(
            self.complete("act", ["activity@category"]),
            "ivity@category",
        )
        self.assertEqual(
            self.complete("activity@", ["activity@category"]),
            "category",
        )
        self.assertEqual(
            self.complete("activity@cat", ["activity@category"]),
            "egory",
        )
        # The '#' parses as part of the activity, not a tag.
        self.assertEqual(
            self.complete("weird #", ["weird #activity"]),
            "activity",
        )

    def test_complete_activity_without_candidates_or_activity(self):
        self.assertIsNone(self.complete("act", []))
        self.assertIsNone(self.complete("", ["activity"]))

    def test_complete_activity_with_significant_trailing_whitespace(self):
        self.assertEqual(
            self.complete("word1 ", ["word1 word2"]),
            "word2",
        )
        self.assertEqual(
            self.complete("activity@word1 ", ["activity@word1 word2"]),
            "word2",
        )
        self.assertEqual(
            self.complete("word1  ", ["word1  yes", "word1 no"]),
            "yes",
        )

    def test_complete_activity_with_ignored_whitespace(self):
        self.assertEqual(
            self.complete(" activity @ cat", ["activity@category"]),
            "egory",
        )
        self.assertEqual(
            self.complete(" activity @ ", ["activity@category"]),
            "category",
        )

    def test_complete_activity_rejects_nonmatching_trailing_spaces(self):
        # two spaces v.s. one
        self.assertIsNone(self.complete("word1  ", ["word1 word2"]))

        self.assertIsNone(self.complete("act ", ["activity"]))

    def test_complete_activity_with_time_prefix(self):
        self.assertEqual(
            self.complete("  09:00   act", ["activity"]),
            "ivity",
        )

    def test_complete_finished_activity(self):
        """The start of the description or category should block completion"""
        self.assertIsNone(self.complete("act,", ["activity"]))
        self.assertIsNone(self.complete("act, description", ["activity@category"]))
        self.assertIsNone(self.complete("act@", ["activity"]))
        self.assertIsNone(self.complete("activity@cat,", ["activity@category"]))

    def test_complete_tag(self):
        self.assertEqual(
            self.complete("activity, #", ["activity, #tag"]),
            "tag",
        )
        self.assertEqual(
            self.complete("activity, #ta", ["activity, #tag"]),
            "g",
        )
        self.assertEqual(
            self.complete("activity, #tag", ["activity, #tag with space"]),
            " with space",
        )
        self.assertEqual(
            self.complete("activity, #tag ", ["activity, #tag with space"]),
            "with space",
        )
        self.assertEqual(
            self.complete("activity, description, #", ["activity, #tag"]),
            "tag",
        )
        self.assertEqual(
            self.complete(
                "activity, description with # in the middle, #", ["activity, #tag"]
            ),
            "tag",
        )

        # Technically, without the '#', these two cases parse as an empty description.
        # We assume the intent is to later write a tag.
        self.assertEqual(
            self.complete("activity,", ["activity, #tag"]),
            " #tag",
        )
        self.assertEqual(
            self.complete("activity, ", ["activity, #tag"]),
            "#tag",
        )

    def test_complete_tag_mixed_into_description(self):
        """Do something reasonable in the get_tags_from_description case"""
        # No autocomplete because we're still in the description section
        self.assertIsNone(
            self.complete(
                "activity@category, desc #tag1 ", ["activity@category, #tag1 #tag2"]
            )
        )
        # Do autocomplete because we're now in the tag section
        self.assertEqual(
            self.complete(
                "activity@category, desc #tag1, #", ["activity@category, #tag1 #tag2"]
            ),
            "tag2",
        )

    def test_complete_tag_with_extraneous_characters(self):
        """Extraneous whitespace and such shouldn't break completion"""
        self.assertEqual(
            self.complete("activity,  #ta", ["activity, #tag1 #tag2"]),
            "g1 #tag2",
        )
        self.assertEqual(
            self.complete("activity ,  #tag1, # , #t", ["activity, #tag1 #tag2"]),
            "ag2",
        )
        self.assertEqual(
            self.complete("activity,  ", ["activity, #tag"]),
            "#tag",
        )
        self.assertEqual(
            self.complete("activity, # ", ["activity, #tag"]),
            "tag",
        )
        self.assertEqual(
            self.complete("activity,  #", ["activity, #tag"]),
            "tag",
        )
        self.assertEqual(
            self.complete("activity,  #tag1  #", ["activity, #tag1 #tag2"]),
            "tag2",
        )
        self.assertEqual(
            self.complete("activity,  #tag1, #", ["activity, #tag1 #tag2"]),
            "tag2",
        )

    @unittest.skip(
        "ideally these cases would work, but they don't with the current implementation",
    )
    def test_complete_tag_known_deficiencies(self):
        self.assertEqual(
            self.complete("activity, #tag1,", ["activity, #tag1 #tag2"]),
            " #tag2",
        )
        self.assertEqual(
            self.complete("activity, #tag1, ", ["activity, #tag1 #tag2"]),
            "#tag2",
        )

    def test_complete_finished_tag(self):
        """An extra nonmatching character should block completion"""
        self.assertIsNone(self.complete("activity, #ta ", ["activity, #tag"]))
        self.assertIsNone(self.complete("activity, #ta,", ["activity, #tag"]))
        self.assertIsNone(self.complete("activity, #ta#", ["activity, #tag"]))

    def test_load_suggestions(self):
        mock_entry = SimpleNamespace(
            storage=SimpleNamespace(
                get_todays_facts=lambda: [],
                get_facts=lambda start, end: [
                    Fact(
                        activity="activity",
                        category="Category",
                        tags=["tag"],
                        start=dt.datetime.now(),
                    ),
                    Fact(
                        activity="activity",
                        category="Category",
                        start=dt.datetime.now(),
                    ),
                ],
                get_activities=lambda: [],
            )
        )

        CmdLineEntry.load_suggestions(mock_entry)

        self.assertEqual(
            [label for label, _ in mock_entry.suggestions],
            [
                "activity@Category",
                "activity@Category, #tag",
            ],
        )


if __name__ == "__main__":
    unittest.main()
