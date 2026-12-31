from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parent.parent / 'maintenance' / 'release.py'

NEWS = """\
## Changes in 3.2.0 (2026-01-10)

Top section body.

## Changes in 3.1.0 (2026-01-15)

Middle body line 1.

### Subsection

Middle body line 2.

## Changes in 3.0.3 (2023-11-19)

Last body line.
"""


class ReleaseTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.news = self.root / 'NEWS.md'
        self.version = self.root / 'src' / 'hamster' / 'VERSION'
        self.version.parent.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def write_files(self, news, version):
        self.news.write_text(news, encoding='utf-8', newline='')
        self.version.write_text(version, encoding='utf-8', newline='')

    def run_release(self, command, version, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), '--root', str(self.root),
             *extra, command, version],
            capture_output=True, text=True)

    def assert_error(self, result, fragment):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(fragment, result.stderr)

    def test_notes_first_middle_last(self):
        self.write_files(NEWS, '3.1.0')
        first = self.run_release('notes', '3.2.0')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, 'Top section body.\n')

        middle = self.run_release('notes', '3.1.0')
        self.assertEqual(middle.returncode, 0, middle.stderr)
        self.assertEqual(
            middle.stdout,
            'Middle body line 1.\n\n### Subsection\n\n'
            'Middle body line 2.\n')

        last = self.run_release('notes', '3.0.3')
        self.assertEqual(last.returncode, 0, last.stderr)
        self.assertEqual(last.stdout, 'Last body line.\n')

    def test_notes_version_compared_literally(self):
        self.write_files(
            '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n', '3.1.0')
        result = self.run_release('notes', '3.1')
        self.assert_error(result, 'no section')
        self.assertEqual(result.stdout, '')

    def test_missing_section(self):
        self.write_files(
            '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n', '3.1.0')
        result = self.run_release('notes', '3.0.3')
        self.assert_error(result, 'no section')

    def test_undated_section(self):
        self.write_files(
            '## Changes in 3.1.0 (unreleased)\n\nBody.\n', '3.1.0')
        result = self.run_release('notes', '3.1.0')
        self.assert_error(result, 'undated')

    def test_prerelease_accepts_unreleased_section(self):
        self.write_files(
            '## Changes in 3.1.0 (unreleased)\n\nBody.\n', '3.1.0')
        check = self.run_release('check', '3.1.0', '--prerelease')
        self.assertEqual(check.returncode, 0, check.stderr)
        notes = self.run_release('notes', '3.1.0', '--prerelease')
        self.assertEqual(notes.returncode, 0, notes.stderr)
        self.assertEqual(notes.stdout, 'Body.\n')

    def test_prerelease_still_requires_dated_or_unreleased_heading(self):
        self.write_files('## Changes in 3.1.0\n\nBody.\n', '3.1.0')
        result = self.run_release('notes', '3.1.0', '--prerelease')
        self.assert_error(result, 'undated')

    def test_prerelease_check_still_requires_matching_version(self):
        self.write_files(
            '## Changes in 3.1.0 (unreleased)\n\nBody.\n', '3.1.0')
        result = self.run_release('check', '3.0.3', '--prerelease')
        self.assert_error(result, 'no section')

    def test_prerelease_check_uses_tag_version_for_version_file(self):
        self.write_files(
            '## Changes in 3.1.0 (unreleased)\n\nBody.\n', '3.1-rc1')
        result = self.run_release(
            'check', '3.1.0', '--prerelease', '--tag-version', '3.1-rc1')
        self.assertEqual(result.returncode, 0, result.stderr)

        self.write_files(
            '## Changes in 3.1.0 (unreleased)\n\nBody.\n', '3.1.0')
        result = self.run_release(
            'check', '3.1.0', '--prerelease', '--tag-version', '3.1-rc1')
        self.assert_error(result, 'VERSION')

    def test_tag_version_rejected_for_notes_and_reset(self):
        self.write_files(NEWS, '3.1.0')
        result = self.run_release(
            'notes', '3.1.0', '--tag-version', '3.1.0')
        self.assertEqual(result.returncode, 2)
        result = self.run_release(
            'reset', '3.1.0', '--tag-version', '3.1.0')
        self.assertEqual(result.returncode, 2)

    def test_duplicate_section(self):
        news = ('## Changes in 3.1.0 (2026-01-15)\n\nOne.\n\n'
                '## Changes in 3.1.0 (2026-01-16)\n\nTwo.\n')
        self.write_files(news, '3.1.0')
        result = self.run_release('notes', '3.1.0')
        self.assert_error(result, 'more than one')

    def test_empty_section(self):
        news = ('## Changes in 3.1.0 (2026-01-15)\n\n \n\n'
                '## Changes in 3.0.3 (2023-11-19)\n\nOld.\n')
        self.write_files(news, '3.1.0')
        result = self.run_release('notes', '3.1.0')
        self.assert_error(result, 'empty')

    def test_invalid_date(self):
        self.write_files(
            '## Changes in 3.1.0 (2026-13-45)\n\nBody.\n', '3.1.0')
        result = self.run_release('notes', '3.1.0')
        self.assert_error(result, 'invalid date')

    def test_check_success_is_silent(self):
        self.write_files(NEWS, '3.2.0')
        result = self.run_release('check', '3.2.0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')

    def test_check_version_mismatch(self):
        self.write_files(NEWS, '3.1.0')
        result = self.run_release('check', '3.2.0')
        self.assert_error(result, 'VERSION')
        self.assertEqual(result.stdout, '')

    def test_check_non_top_section(self):
        news = ('## Unreleased changes\n\n\n'
                '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n')
        self.write_files(news, '3.1.0')
        result = self.run_release('check', '3.1.0')
        self.assert_error(result, 'not the first')

    def test_reset_normal_and_idempotent(self):
        original_news = (
            '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n')
        self.write_files(original_news, '3.1.0')

        first = self.run_release('reset', '3.1.0')
        self.assertEqual(first.returncode, 0, first.stderr)
        expected_news = (
            '## Unreleased changes\n\n\n'
            '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n')
        self.assertEqual(
            self.news.read_bytes().decode('utf-8'),
            expected_news)
        self.assertEqual(self.version.read_bytes(), b'unreleased')
        after_first = (self.news.read_bytes(), self.version.read_bytes())

        second = self.run_release('reset', '3.1.0')
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(
            (self.news.read_bytes(), self.version.read_bytes()),
            after_first)

    def test_reset_already_reset(self):
        news = ('## Unreleased changes\n\n\n'
                '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n')
        self.write_files(news, 'unreleased')
        news_before = self.news.read_bytes()
        version_before = self.version.read_bytes()
        result = self.run_release('reset', '3.1.0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.news.read_bytes(), news_before)
        self.assertEqual(self.version.read_bytes(), version_before)

    def test_reset_wrong_top_heading(self):
        news = '## Changes in 3.2.0 (2026-01-10)\n\nFuture.\n'
        self.write_files(news, '3.1.0')
        result = self.run_release('reset', '3.1.0')
        self.assert_error(result, 'first NEWS.md heading')
        self.assertEqual(self.news.read_bytes(), news.encode())
        self.assertEqual(self.version.read_bytes(), b'3.1.0')

    def test_reset_wrong_version_touches_nothing(self):
        news = '## Changes in 3.1.0 (2026-01-15)\n\nBody.\n'
        self.write_files(news, '9.9.9')
        result = self.run_release('reset', '3.1.0')
        self.assert_error(result, 'VERSION')
        self.assertEqual(self.news.read_bytes(), news.encode())
        self.assertEqual(self.version.read_bytes(), b'9.9.9')

    def test_reset_writes_version_without_trailing_newline(self):
        self.write_files(
            '## Changes in 3.1.0 (2026-01-15)\n\nBody.', '3.1.0')
        result = self.run_release('reset', '3.1.0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.version.read_bytes(), b'unreleased')
        self.assertFalse(self.version.read_bytes().endswith(b'\n'))
        self.assertTrue(self.news.read_bytes().endswith(b'Body.'))

    def test_usage_error(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--root', str(self.root)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        result = self.run_release('notes', 'v3.1.0')
        self.assertEqual(result.returncode, 2)


if __name__ == '__main__':
    unittest.main()
