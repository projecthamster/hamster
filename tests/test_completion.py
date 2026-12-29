"""Tests for the Bash completion script."""

import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
COMPLETION = ROOT / "src" / "hamster.bash"

LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
COMMANDS = {
    "activities", "add", "about", "categories", "continue", "current", "edit",
    "export", "list", "overview", "preferences", "prefs", "resume", "search",
    "start", "stop", "track", "toggle", "version", "--exit-all", "--log",
    "--help", "-h",
}

FAKE_COMMAND = """#!/bin/sh
if [ "${1-}" = "assist" ]; then
    case "${2-}" in
        start)
            case "${3-}" in
                a*) printf '%s\\n' "alpha" "alpha@cat" ;;
                b*) printf '%s\\n' "Beta With Space" ;;
                *) printf '%s\\n' "alpha" "alpha@cat" "Beta With Space" ;;
            esac
            ;;
        export)
            case "${3-}" in
                h*) printf '%s\\n' html ;;
                t*) printf '%s\\n' tsv ;;
                "") printf '%s\\n' html tsv xml ical json ;;
            esac
            ;;
    esac
fi
printf '%s %s\\n' "${0##*/}" "$*" >> "$HAMSTER_TEST_LOG"
"""


@unittest.skipUnless(shutil.which("bash"), "bash is not installed")
class BashCompletionTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bindir = Path(self.temp.name) / "bin"
        self.bindir.mkdir()
        self.log = Path(self.temp.name) / "calls"
        for name in ("hamster", "org.gnome.Hamster"):
            command = self.bindir / name
            command.write_text(FAKE_COMMAND)
            command.chmod(0o755)

    def complete(self, words):
        script = """
source {completion}
COMP_WORDS=({words})
COMP_CWORD={cword}
_hamster
if [ "${{#COMPREPLY[@]}}" -gt 0 ]; then
    printf '%s\\n' "${{COMPREPLY[@]}}"
fi
""".format(
            completion=shlex.quote(str(COMPLETION)),
            words=" ".join(shlex.quote(word) for word in words),
            cword=len(words) - 1,
        )
        env = os.environ.copy()
        env["PATH"] = str(self.bindir) + os.pathsep + "/usr/bin:/bin"
        env["HAMSTER_TEST_LOG"] = str(self.log)
        result = subprocess.run(
            ["bash", "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_top_level_completes_all_commands_and_options(self):
        completions = self.complete(["hamster", ""])
        self.assertEqual(set(completions), COMMANDS)
        self.assertEqual(len(completions), len(COMMANDS))

    def test_prefixes_match_commands_and_options(self):
        self.assertEqual(self.complete(["hamster", "--ex"]), ["--exit-all"])
        self.assertEqual(self.complete(["hamster", "--lo"]), ["--log"])
        self.assertEqual(self.complete(["hamster", "pre"]), [
            "preferences", "prefs",
        ])

    def test_actions_still_complete_after_leading_global_option(self):
        completions = self.complete(["hamster", "--log", "DEBUG", ""])
        self.assertEqual(set(completions), COMMANDS)

    def test_log_levels_complete(self):
        self.assertEqual(
            self.complete(["hamster", "--log", ""]), LOG_LEVELS)
        self.assertEqual(
            self.complete(["hamster", "--log", "DE"]), ["DEBUG"])
        self.assertEqual(
            self.complete(["hamster", "--log=DE"]), ["--log=DEBUG"])

    def test_export_completes_formats_only_for_first_argument(self):
        self.assertEqual(
            self.complete(["hamster", "export", ""]),
            ["html", "tsv", "xml", "ical", "json"],
        )
        self.assertEqual(self.complete(["hamster", "export", "h"]), ["html"])
        self.assertEqual(self.complete(["hamster", "export", "html", ""]), [])

    def test_activity_completion_for_add_start_and_track(self):
        for action in ("add", "start", "track"):
            with self.subTest(action=action):
                self.assertEqual(
                    self.complete(["hamster", action, ""]),
                    ["alpha", "alpha@cat", "Beta With Space"],
                )
        self.assertEqual(
            self.complete(["hamster", "add", "a"]), ["alpha", "alpha@cat"])
        self.assertEqual(self.complete(["hamster", "start", "b"]), [
            "Beta With Space",
        ])
        self.assertEqual(self.complete(["hamster", "start", "alpha", ""]), [])

    def test_resume_completes_no_gap_for_first_argument_only(self):
        self.assertEqual(self.complete(["hamster", "resume", ""]), ["--no-gap"])
        self.assertEqual(
            self.complete(["hamster", "resume", "--n"]), ["--no-gap"])
        self.assertEqual(
            self.complete(["hamster", "resume", "--no-gap", ""]), [])
        self.assertEqual(self.complete(["hamster", "continue", ""]), [])
        self.assertEqual(self.complete(["hamster", "continue", "--"]), [])

    def test_no_argument_completion_after_simple_commands(self):
        self.assertEqual(self.complete(["hamster", "current", ""]), [])
        self.assertEqual(self.complete(["hamster", "stop", "--"]), [])
        self.assertEqual(self.complete(["hamster", "--exit-all", ""]), [])

    def test_uses_invoked_command_for_helper_queries(self):
        self.assertEqual(
            self.complete(["org.gnome.Hamster", "export", ""]),
            ["html", "tsv", "xml", "ical", "json"],
        )
        self.assertEqual(
            self.log.read_text().splitlines(),
            ["org.gnome.Hamster assist export "],
        )


if __name__ == "__main__":
    unittest.main()
