#!/usr/bin/env python3
"""Check and update Hamster release metadata (NEWS.md and VERSION).

Usage:

    python3 maintenance/release.py [--root DIR] [--prerelease]
        [--tag-version TAG_VERSION] {check,notes,reset} VERSION

VERSION is the release version without the leading "v".

For prerelease tags, `--prerelease` lets `check` and `notes` accept an
undated "## Changes in VERSION (unreleased)" NEWS section. `--tag-version`
makes `check` compare src/hamster/VERSION against the tag version instead
of VERSION.

Exit codes: 0 success or nothing to do; 1 precondition failed (nothing is
written); 2 usage error.
"""

import argparse
from datetime import date
from pathlib import Path
import re
import sys


NEWS = 'NEWS.md'
VERSION_FILE = 'src/hamster/VERSION'
UNRELEASED_HEADING = '## Unreleased changes'


class ReleaseError(Exception):
    pass


def _version_arg(value):
    if not value or value.startswith('v'):
        raise argparse.ArgumentTypeError(
            "version must be given without the leading 'v'")
    if value != value.strip():
        raise argparse.ArgumentTypeError('version must not contain whitespace')
    return value


def read_text(path):
    try:
        with open(path, encoding='utf-8', newline='') as f:
            return f.read()
    except FileNotFoundError:
        raise ReleaseError(f'{path}: file not found')
    except (OSError, UnicodeDecodeError) as exc:
        raise ReleaseError(f'{path}: cannot read: {exc}')


def write_text(path, text):
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
    except OSError as exc:
        raise ReleaseError(f'{path}: cannot write: {exc}')


def _line_body(line):
    return line.rstrip('\r\n')


def dated_heading_re(version):
    return re.compile(
        r'^## Changes in ' + re.escape(version) +
        r' \((\d{4}-\d{2}-\d{2})\)\s*$')


def trim_blank_lines(lines):
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def find_section(text, version, allow_unreleased=False):
    """Return (heading_index, raw_body) for the NEWS section of version."""
    strict = dated_heading_re(version)
    unreleased = re.compile(
        r'^## Changes in ' + re.escape(version) + r' \(unreleased\)\s*$')
    candidate = re.compile(
        r'^## Changes in ' + re.escape(version) + r'(?:$|[ \t(])')
    lines = text.splitlines(keepends=True)
    matches = []
    for index, line in enumerate(lines):
        body = _line_body(line)
        if not candidate.match(body):
            continue
        matched = strict.match(body)
        matches.append((
            index,
            matched.group(1) if matched else None,
            bool(unreleased.match(body)),
        ))
    if not matches:
        raise ReleaseError(
            f'no section "## Changes in {version} (YYYY-MM-DD)" in {NEWS}')
    if len(matches) > 1:
        raise ReleaseError(
            f'more than one NEWS.md heading for version {version}')
    index, datestr, is_unreleased = matches[0]
    if datestr is None:
        if not (allow_unreleased and is_unreleased):
            raise ReleaseError(
                f'NEWS.md section for {version} is undated or "(unreleased)"')
    else:
        try:
            date.fromisoformat(datestr)
        except ValueError:
            raise ReleaseError(
                f'NEWS.md section for {version} has invalid date {datestr!r}')
    end = len(lines)
    for other in range(index + 1, len(lines)):
        if lines[other].startswith('## '):
            end = other
            break
    return index, ''.join(lines[index + 1:end])


def extract_notes(text, version, require_first=False, allow_unreleased=False):
    lines = text.splitlines(keepends=True)
    index, body = find_section(
        text, version, allow_unreleased=allow_unreleased)
    if require_first:
        first = next(
            (i for i, line in enumerate(lines) if line.startswith('## ')),
            None)
        if first != index:
            found = _line_body(lines[first]) if first is not None else None
            raise ReleaseError(
                f'NEWS.md section for {version} is not the first "## " '
                f'heading (found {found!r})')
    notes_lines = trim_blank_lines(body.splitlines(keepends=True))
    notes = ''.join(notes_lines)
    if not notes.strip():
        raise ReleaseError(f'NEWS.md section for {version} is empty')
    return notes


def cmd_check(root, version, prerelease=False, tag_version=None):
    news = read_text(root / NEWS)
    extract_notes(
        news, version, require_first=True, allow_unreleased=prerelease)
    expected = tag_version or version
    version_text = read_text(root / VERSION_FILE)
    if version_text.strip() != expected:
        raise ReleaseError(
            f'{VERSION_FILE} is {version_text.strip()!r}, '
            f'expected {expected!r}')


def cmd_notes(root, version, prerelease=False):
    news = read_text(root / NEWS)
    notes = extract_notes(news, version, allow_unreleased=prerelease)
    sys.stdout.write(notes)


def cmd_reset(root, version):
    news_path = root / NEWS
    version_path = root / VERSION_FILE
    news = read_text(news_path)
    version_raw = read_text(version_path)

    current = version_raw.strip()
    if current not in (version, 'unreleased'):
        raise ReleaseError(
            f'{VERSION_FILE} is {current!r}, expected {version!r} or '
            "'unreleased'")

    lines = news.splitlines(keepends=True)
    first_index = next(
        (i for i, line in enumerate(lines) if line.startswith('## ')),
        None)
    if first_index is None:
        raise ReleaseError(f'{NEWS} has no "## " heading')
    first = _line_body(lines[first_index])
    strict = dated_heading_re(version)
    matched = strict.match(first)
    if first == UNRELEASED_HEADING:
        new_news = news
    elif matched:
        try:
            date.fromisoformat(matched.group(1))
        except ValueError:
            raise ReleaseError(
                f'NEWS.md section for {version} has invalid date '
                f'{matched.group(1)!r}')
        new_news = UNRELEASED_HEADING + '\n\n\n' + news
    else:
        raise ReleaseError(
            f'first {NEWS} heading is {first!r}, expected '
            f'{UNRELEASED_HEADING!r} or a dated {version!r} heading')

    new_version = 'unreleased'
    if new_news == news and version_raw == new_version:
        return
    if new_news != news:
        write_text(news_path, new_news)
    if version_raw != new_version:
        write_text(version_path, new_version)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Check and update Hamster release metadata.')
    parser.add_argument(
        '--root', default=None,
        help='repository root (default: parent of maintenance/)')
    parser.add_argument(
        '--prerelease', action='store_true',
        help='accept an undated "(unreleased)" NEWS heading')
    parser.add_argument(
        '--tag-version', type=_version_arg, default=None,
        help='expected src/hamster/VERSION (default: VERSION)')
    parser.add_argument('command', choices=['check', 'notes', 'reset'])
    parser.add_argument(
        'version', type=_version_arg,
        help='release version without the leading "v"')
    args = parser.parse_args(argv)

    if args.root is None:
        root = Path(__file__).resolve().parent.parent
    else:
        root = Path(args.root)

    try:
        if args.command == 'check':
            cmd_check(
                root, args.version, prerelease=args.prerelease,
                tag_version=args.tag_version)
        elif args.command == 'notes':
            if args.tag_version:
                parser.error('--tag-version is only valid with check')
            cmd_notes(root, args.version, prerelease=args.prerelease)
        elif args.prerelease or args.tag_version:
            parser.error(
                '--prerelease and --tag-version are only valid with '
                'check and notes')
        else:
            cmd_reset(root, args.version)
    except ReleaseError as exc:
        print(f'release.py: error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
