#!/usr/bin/env python3
"""Generate the Hamster gettext template from po/POTFILES.in.

Usage:

    python3 maintenance/update_pot.py [-o FILE]

The default output is po/hamster.pot (git-ignored; never committed).
po/POTFILES.in is the only source list. Sources are grouped by type and
extracted with explicit xgettext calls so the result is the same on gettext
0.21 and later. The template is written to a temporary file and moved into
place only on success.

Exit codes: 0 success; 1 error (nothing written); 2 usage error.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


POTFILES = 'po/POTFILES.in'
DEFAULT_OUTPUT = 'po/hamster.pot'
MSGID_BUGS = 'https://github.com/projecthamster/hamster/issues'
GTK_ITS = 'po/its/gtkbuilder.its'
GSCHEMA_ITS = 'po/its/gschema.its'

SOURCE_TYPES = ('python', 'gtkbuilder', 'gschema', 'desktop')

TYPE_ARGS = {
    'python': ['-L', 'Python', '-k', '-k_', '-kN_', '-kC_:1c,2'],
    'gtkbuilder': [f'--its={GTK_ITS}'],
    'gschema': [f'--its={GSCHEMA_ITS}'],
    'desktop': ['-L', 'Desktop', '-k', '-kName', '-kComment', '-kKeywords'],
}


class UpdateError(Exception):
    pass


def source_type(path):
    if path.endswith('.py'):
        return 'python'
    if path.endswith('.ui'):
        return 'gtkbuilder'
    if path.endswith('.gschema.xml'):
        return 'gschema'
    if path.endswith('.desktop.in'):
        return 'desktop'
    raise UpdateError(f'{path}: unknown source type')


def read_groups(root):
    potfiles = root / POTFILES
    try:
        text = potfiles.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise UpdateError(f'{POTFILES}: file not found')
    except (OSError, UnicodeDecodeError) as exc:
        raise UpdateError(f'{POTFILES}: cannot read: {exc}')

    groups = {name: [] for name in SOURCE_TYPES}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if not (root / line).is_file():
            raise UpdateError(f'{POTFILES}:{lineno}: {line}: file not found')
        groups[source_type(line)].append(line)
    return groups


def common_args(output):
    return [
        '--from-code=UTF-8',
        '--add-comments=Translators:',
        '--package-name=hamster',
        f'--msgid-bugs-address={MSGID_BUGS}',
        '-o', str(output),
    ]


def run_xgettext(args, root):
    try:
        result = subprocess.run(['xgettext', *args], cwd=str(root))
    except FileNotFoundError:
        raise UpdateError('xgettext: command not found')
    if result.returncode != 0:
        raise UpdateError(
            f'xgettext failed with exit code {result.returncode}')


def build_template(root, output):
    if not shutil.which('xgettext'):
        raise UpdateError('xgettext: command not found')
    groups = read_groups(root)
    files = [path for name in SOURCE_TYPES for path in groups[name]]
    if not files:
        raise UpdateError(f'{POTFILES}: no source files')

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
            prefix='.update_pot.', dir=str(output.parent)) as tmpdir:
        temp_output = Path(tmpdir) / output.name
        joined = False
        for name in SOURCE_TYPES:
            paths = groups[name]
            if not paths:
                continue
            args = common_args(temp_output)
            if joined:
                args.append('-j')
            args.extend(TYPE_ARGS[name])
            args.extend(paths)
            run_xgettext(args, root)
            joined = True
        os.replace(temp_output, output)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Generate the Hamster gettext template.')
    parser.add_argument(
        '-o', '--output', default=None, metavar='FILE',
        help=f'output template (default: {DEFAULT_OUTPUT})')
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parent.parent
    if args.output is None:
        output = root / DEFAULT_OUTPUT
    else:
        output = Path(os.path.abspath(args.output))

    try:
        build_template(root, output)
    except UpdateError as exc:
        print(f'update_pot.py: error: {exc}', file=sys.stderr)
        return 1
    except OSError as exc:
        print(f'update_pot.py: error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
