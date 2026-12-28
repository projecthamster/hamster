"""Check that the gettext template is complete and safe to merge.

The expected strings are found independently of gettext and POTFILES.in so a
missing source entry or a broken ITS rule shows up here.
"""

import ast
import gettext
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent.parent
TOOLS = ("xgettext", "msgmerge", "msgfmt")
TRANSLATABLE = {"1", "yes", "y", "true", "TRUE", "t"}


def _source_list(path):
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            entries.append(line)
    return entries


def _is_skipped(relpath, skipped):
    for entry in skipped:
        prefix = entry.rstrip("/")
        if relpath == prefix or relpath.startswith(prefix + "/"):
            return True
    return False


def _literal(node, where):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise AssertionError(
        f"{where}: translatable argument is not a string literal"
    )


def _python_strings(root):
    result = {}
    for path in sorted((root / "src").rglob("*.py")):
        relpath = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        keys = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not isinstance(func, ast.Name) or func.id not in ("_", "N_", "C_"):
                continue
            where = f"{relpath}:{node.lineno}"
            if node.keywords:
                raise AssertionError(f"{where}: unexpected keyword argument")
            if func.id == "C_":
                if len(node.args) != 2:
                    raise AssertionError(f"{where}: C_ expects 2 arguments")
                context = _literal(node.args[0], where)
                message = _literal(node.args[1], where)
                keys.add(context + "\x04" + message)
            else:
                if len(node.args) != 1:
                    raise AssertionError(
                        f"{where}: {func.id} expects 1 argument"
                    )
                keys.add(_literal(node.args[0], where))
        if keys:
            result[relpath] = keys
    return result


def _ui_strings(root):
    result = {}
    for path in sorted((root / "data").glob("*.ui")):
        relpath = path.relative_to(root).as_posix()
        tree = ET.parse(path)
        keys = set()
        for elem in tree.getroot().iter():
            if elem.attrib.get("translatable") not in TRANSLATABLE:
                continue
            message = "".join(elem.itertext())
            context = elem.attrib.get("context")
            if context is not None:
                message = context + "\x04" + message
            keys.add(message)
        if keys:
            result[relpath] = keys
    return result


def _collapse(text):
    return " ".join(text.split())


def _schema_strings(root):
    result = {}
    for path in sorted((root / "data").glob("*.gschema.xml")):
        relpath = path.relative_to(root).as_posix()
        tree = ET.parse(path)
        keys = set()
        for elem in tree.getroot().iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag in ("summary", "description"):
                message = _collapse("".join(elem.itertext()))
                if message:
                    keys.add(message)
            elif tag == "default" and "l10n" in elem.attrib:
                message = "".join(elem.itertext()).strip()
                if not message:
                    continue
                context = elem.attrib.get("context")
                if context is not None:
                    message = context + "\x04" + message
                keys.add(message)
        if keys:
            result[relpath] = keys
    return result


def _expected_strings(root):
    result = {}
    for finder in (_python_strings, _ui_strings, _schema_strings):
        result.update(finder(root))
    return result


def _run(args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(
            "command failed: " + " ".join(str(arg) for arg in args) +
            "\n" + result.stderr
        )
    return result


def _load_mo(path):
    with open(path, "rb") as handle:
        return gettext.GNUTranslations(handle)


def _find_losses(template, expected_keys, tempdir):
    losses = []
    before_mo = tempdir / "before.mo"
    merged_po = tempdir / "merged.po"
    after_mo = tempdir / "after.mo"
    for po in sorted((ROOT / "po").glob("*.po")):
        _run(["msgfmt", "-o", str(before_mo), str(po)])
        _run([
            "msgmerge", "--no-fuzzy-matching", "-q",
            "-o", str(merged_po), str(po), str(template),
        ])
        _run(["msgfmt", "-o", str(after_mo), str(merged_po)])
        before = _load_mo(before_mo)
        after = _load_mo(after_mo)
        for key in sorted(expected_keys):
            if key not in before._catalog:
                continue
            if key not in after._catalog:
                losses.append((po.name, key, "translation missing"))
            elif before._catalog[key] != after._catalog[key]:
                losses.append((
                    po.name, key,
                    f"{before._catalog[key]!r} became "
                    f"{after._catalog[key]!r}",
                ))
    return losses


def _entry_field(entry, name):
    prefix = name + " "
    parts = []
    collecting = False
    for line in entry.splitlines():
        if line.startswith(prefix):
            parts.append(line[len(prefix):].strip())
            collecting = True
        elif collecting:
            if line.startswith('"'):
                parts.append(line.strip())
            else:
                break
    if not parts:
        return None
    return "".join(ast.literal_eval(part) for part in parts)


def _po_keys(text):
    keys = set()
    for entry in text.split("\n\n"):
        msgid = _entry_field(entry, "msgid")
        if not msgid:
            continue
        context = _entry_field(entry, "msgctxt")
        if context is not None:
            msgid = context + "\x04" + msgid
        keys.add(msgid)
    return keys


def _remove_po_entries(text, keys):
    kept = []
    for entry in text.split("\n\n"):
        msgid = _entry_field(entry, "msgid")
        if msgid is not None and msgid in keys:
            continue
        context = _entry_field(entry, "msgctxt")
        if context is not None:
            msgid = context + "\x04" + (msgid or "")
            if msgid in keys:
                continue
        kept.append(entry)
    return "\n\n".join(kept)


@unittest.skipUnless(
    all(shutil.which(tool) for tool in TOOLS),
    "gettext tools are not installed",
)
class I18nTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        cls.template = cls.directory / "hamster.pot"

        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "maintenance/update_pot.py"),
                "-o", str(cls.template),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise AssertionError(
                "update_pot.py failed with exit code "
                f"{result.returncode}:\n{result.stderr}"
            )

        cls.template_keys = _po_keys(
            cls.template.read_text(encoding="utf-8")
        )

        cls.listed = set(_source_list(ROOT / "po/POTFILES.in"))
        cls.skipped = _source_list(ROOT / "po/POTFILES.skip")
        cls.expected = _expected_strings(ROOT)
        cls.required_keys = set()
        for path, keys in cls.expected.items():
            if not _is_skipped(path, cls.skipped):
                cls.required_keys.update(keys)

    def test_translatable_sources_are_listed(self):
        for path in sorted(self.expected):
            with self.subTest(source=path):
                self.assertTrue(
                    path in self.listed or _is_skipped(path, self.skipped),
                    f"{path} has translatable strings but is not in "
                    "po/POTFILES.in or po/POTFILES.skip",
                )

    def test_template_contains_all_expected_strings(self):
        missing = sorted(self.required_keys - self.template_keys)
        self.assertEqual(missing, [])

        named = [
            "Time Tracker Preferences",
            "Tracking",
            "Close",
            "Categories and Tags",
            "Work",
            "Total",
            "At what time does the day start (defaults to 5:30AM)",
            "html report\x04%b %d, %Y",
        ]
        for key in named:
            with self.subTest(msgid=key):
                self.assertIn(key, self.template_keys)

    def test_merging_template_preserves_translations(self):
        with tempfile.TemporaryDirectory() as tmp:
            losses = _find_losses(
                self.template, self.required_keys, Path(tmp)
            )
        self.assertEqual(losses, [])

    def test_comparison_reports_removed_ui_strings(self):
        ui_file = "data/date_range.ui"
        removed = self.expected[ui_file]
        filtered_text = _remove_po_entries(
            self.template.read_text(encoding="utf-8"), removed
        )
        with tempfile.TemporaryDirectory() as tmp:
            tempdir = Path(tmp)
            filtered = tempdir / "missing-ui.pot"
            filtered.write_text(filtered_text, encoding="utf-8")
            losses = _find_losses(filtered, self.required_keys, tempdir)
        self.assertTrue(losses, "removing UI strings was not detected")
        self.assertTrue(
            any(key in removed for _, key, _ in losses),
            f"expected a loss from {ui_file}, got {losses}",
        )


if __name__ == "__main__":
    unittest.main()
