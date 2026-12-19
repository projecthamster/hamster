"""Locale-agnostic layout regression test for issue #756.

Renders a real FactTree on an X display (run under xvfb-run) for every
hamster translation in ``po/*.po`` that maps to an installed system locale,
saves a PNG screenshot per tested locale, and verifies that localized column
widths fit their text. Locales missing from the system are skipped; if no
translation locale is usable, the test falls back to always-available C
locales so basic layout is still validated (and skips only if those are
unusable too).
"""

import locale
import os
import struct
import sys
import traceback
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from hamster.lib import datetime as dt
from hamster.lib import graphics
from hamster.lib.fact import Fact
from hamster.widgets import facttree as facttree_module
from hamster.widgets.facttree import FactTree


class _DummyActionRow:
    """Stand-in for the unused hover ActionRow (avoids icon loading)."""

    def __init__(self):
        self.visible = False
        self.x = 0
        self.y = 0
        self.width = 50


FALLBACK_LOCALES = ("C", "C.utf8", "POSIX")
LOCALE_CODE_ALIASES = {
    "ar": "ar_EG",
}


def _translation_locale_codes():
    """Return sorted, deduplicated translation codes from po/*.po stems."""
    po_dir = Path(__file__).resolve().parent.parent / "po"
    codes = []
    seen = set()
    for path in sorted(po_dir.glob("*.po")):
        code = path.stem
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def _candidate_locales_for_code(code):
    """Expand a po locale code to plausible system locale names."""
    normalized = locale.normalize(code)
    base = normalized
    if "." in normalized:
        before, rest = normalized.split(".", 1)
        modifier = "@" + rest.split("@", 1)[1] if "@" in rest else ""
        base = before + modifier
    if "@" in base:
        head, modifier = base.split("@", 1)
        suffix = "@" + modifier
    else:
        head = base
        suffix = ""

    candidates = [
        head + ".UTF-8" + suffix,
        head + ".utf8" + suffix,
        head + suffix,
        code,
    ]
    alias = LOCALE_CODE_ALIASES.get(code)
    if alias:
        candidates.extend(
            [
                alias + ".UTF-8",
                alias + ".utf8",
                alias,
            ]
        )
    deduped = []
    seen = set()
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            deduped.append(candidate)
    return deduped


def _discover_locales():
    """Return accepted locales, skipped po codes, and fallback flag."""
    original = locale.setlocale(locale.LC_TIME)
    usable = []
    seen = set()
    skipped = []
    fallback_used = False
    try:
        for code in _translation_locale_codes():
            for name in _candidate_locales_for_code(code):
                try:
                    locale.setlocale(locale.LC_TIME, name)
                except locale.Error:
                    continue
                finally:
                    locale.setlocale(locale.LC_TIME, original)
                if name not in seen:
                    seen.add(name)
                    usable.append(name)
                break
            else:
                skipped.append(code)

        if not usable:
            fallback_used = True
            for name in FALLBACK_LOCALES:
                try:
                    locale.setlocale(locale.LC_TIME, name)
                except locale.Error:
                    continue
                finally:
                    locale.setlocale(locale.LC_TIME, original)
                if name not in seen:
                    seen.add(name)
                    usable.append(name)
    finally:
        locale.setlocale(locale.LC_TIME, original)
    return usable, skipped, fallback_used


def _localized_strings(when, locale_name):
    """Compute localized weekday and month/day strings for `when`."""
    original = locale.setlocale(locale.LC_TIME)
    try:
        locale.setlocale(locale.LC_TIME, locale_name)
        return when.strftime("%A"), when.strftime("%b %d")
    finally:
        locale.setlocale(locale.LC_TIME, original)


def _sanitize_locale(locale_name):
    return "".join(
        char if char.isalnum() or char == "_" else "_" for char in locale_name
    )


def _opaque_mix(ca, cb, xb):
    """Gdk.RGBA helper that works with this PyGObject version.

    The test only needs the date column painted visibly in the screenshot;
    layout assertions below are independent of colors.
    """
    rgba = Gdk.RGBA()
    rgba.red = (1 - xb) * ca.red + xb * cb.red
    rgba.green = (1 - xb) * ca.green + xb * cb.green
    rgba.blue = (1 - xb) * ca.blue + xb * cb.blue
    rgba.alpha = (1 - xb) * ca.alpha + xb * cb.alpha
    return rgba


class TestIssue756LocaleLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("DISPLAY"):
            raise unittest.SkipTest("needs an X display (run under xvfb-run)")
        cls.locales, skipped_codes, fallback_used = _discover_locales()
        print(
            "issue756: tested locales: "
            + (", ".join(cls.locales) or "(none)"),
            file=sys.stderr,
        )
        if fallback_used:
            print(
                "issue756: C/C.utf8/POSIX fallback used, tested locales: "
                + (", ".join(cls.locales) or "(none)"),
                file=sys.stderr,
            )
        if skipped_codes:
            print(
                "issue756: skipped po/*.po codes with no usable system "
                "locale: " + ", ".join(skipped_codes),
                file=sys.stderr,
            )
        else:
            print(
                "issue756: skipped po/*.po codes: none",
                file=sys.stderr,
            )
        non_fallback_locales = [
            name for name in cls.locales if name not in FALLBACK_LOCALES
        ]
        if os.environ.get("CI") and not non_fallback_locales:
            raise AssertionError(
                "issue756 CI safeguard: no non-C translation locale ran; "
                f"tested locales={cls.locales!r}; "
                "skipped po/*.po codes="
                f"{skipped_codes!r}. Install/generate translation locales "
                "(e.g. de_DE.UTF-8 ru_RU.UTF-8 ja_JP.UTF-8 ar_EG.UTF-8) "
                "in CI."
            )
        if not cls.locales:
            raise unittest.SkipTest("no usable locales installed")
        repo_root = Path(__file__).resolve().parent.parent
        cls.artifact_dir = Path(
            os.environ.get("HAMSTER_TEST_ARTIFACT_DIR")
            or repo_root / "build" / "test-artifacts"
        )
        cls.artifact_dir.mkdir(parents=True, exist_ok=True)

    def test_columns_fit_localized_text_across_locales(self):
        fact = Fact(
            activity="Locale layout test",
            category="Prüfung",
            start_time=dt.datetime(2026, 12, 17, 9, 0),
            end_time=dt.datetime(2026, 12, 17, 10, 0),
        )
        ref_date = dt.datetime(2026, 12, 17, 9, 0)

        for locale_name in self.locales:
            with self.subTest(locale=locale_name):
                self._check_locale(locale_name, fact, ref_date)

    def _check_locale(self, locale_name, fact, ref_date):
        weekday, monthday = _localized_strings(ref_date, locale_name)
        screenshot = (
            self.artifact_dir
            / f"issue756_{_sanitize_locale(locale_name)}.png"
        )

        old_locale = locale.setlocale(locale.LC_TIME)
        old_mix = graphics.Colors.mix
        old_action_row = facttree_module.ActionRow
        result = {}

        try:
            graphics.Colors.mix = _opaque_mix
            facttree_module.ActionRow = _DummyActionRow
            app = Gtk.Application(
                application_id="org.gnome.Hamster.TestIssue756",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )

            def activate(application):
                try:
                    # GTK resets the C locale during startup; set it before
                    # drawing.
                    locale.setlocale(locale.LC_TIME, locale_name)
                    window = Gtk.ApplicationWindow(application=application)
                    window.set_default_size(700, 300)
                    tree = FactTree()
                    window.set_child(tree)
                    tree.set_facts([fact])
                    window.present()

                    attempts = {"n": 0}

                    def capture():
                        attempts["n"] += 1
                        if not (
                            tree.get_width()
                            and tree.visible_range is not None
                            and tree.date_label.text
                        ):
                            if attempts["n"] >= 40:
                                result["error"] = (
                                    "FactTree did not render in time"
                                )
                                application.quit()
                                return False
                            return True

                        try:
                            date_layout = tree.date_label.layout
                            tree.fact_row.set_fact(fact)

                            result.update(
                                {
                                    "date_text": tree.date_label.text,
                                    "date_text_width": (
                                        date_layout.get_pixel_size()[0]
                                    ),
                                    "date_layout_width": date_layout.get_width()
                                    / Pango.SCALE,
                                    "date_x": tree.date_label.x,
                                    "time_width": (
                                        tree.fact_row.time_label.layout
                                        .get_pixel_size()[0]
                                    ),
                                    "activity_x": (
                                        tree.fact_row.activity_label.x
                                    ),
                                    "width": tree.get_width(),
                                    "height": tree.get_height(),
                                }
                            )

                            canvas_width = tree.get_width()
                            canvas_height = tree.get_height()
                            surface = cairo.ImageSurface(
                                cairo.FORMAT_ARGB32,
                                canvas_width,
                                canvas_height,
                            )
                            context = cairo.Context(surface)
                            success, bg = tree.style.lookup_color(
                                "theme_bg_color"
                            )
                            if success:
                                context.set_source_rgba(
                                    bg.red, bg.green, bg.blue, bg.alpha
                                )
                            else:
                                context.set_source_rgb(1, 1, 1)
                            context.paint()
                            tree._do_draw(
                                tree, context, canvas_width, canvas_height
                            )
                            surface.write_to_png(str(screenshot))

                            png_surface = cairo.ImageSurface.create_from_png(
                                str(screenshot)
                            )
                            width = png_surface.get_width()
                            height = png_surface.get_height()
                            stride = png_surface.get_stride()
                            surface_format = png_surface.get_format()
                            pixels = bytes(png_surface.get_data())

                            if surface_format == cairo.FORMAT_ARGB32:
                                bytes_per_pixel = 4
                            elif surface_format == cairo.FORMAT_RGB24:
                                bytes_per_pixel = (
                                    3 if stride == width * 3 else 4
                                )
                            else:
                                raise AssertionError(
                                    "unexpected PNG surface format "
                                    f"{surface_format}"
                                )

                            def rgb_at(x, y):
                                offset = y * stride + x * bytes_per_pixel
                                if bytes_per_pixel == 3:
                                    return pixels[offset:offset + 3]
                                if sys.byteorder == "little":
                                    return bytes(
                                        (
                                            pixels[offset + 2],
                                            pixels[offset + 1],
                                            pixels[offset],
                                        )
                                    )
                                return bytes(
                                    (
                                        pixels[offset + 1],
                                        pixels[offset + 2],
                                        pixels[offset + 3],
                                    )
                                )

                            background = rgb_at(5, height - 10)
                            ink = []
                            for y in range(min(60, height)):
                                for x in range(105):
                                    rgb = rgb_at(x, y)
                                    if any(
                                        abs(
                                            rgb[channel]
                                            - background[channel]
                                        )
                                        > 20
                                        for channel in range(3)
                                    ):
                                        ink.append((x, y))
                            if ink:
                                result["ink_bbox"] = (
                                    min(x for x, _ in ink),
                                    min(y for _, y in ink),
                                    max(x for x, _ in ink),
                                    max(y for _, y in ink),
                                )
                                result["ink_pixels"] = len(ink)
                            else:
                                result["ink_bbox"] = None
                                result["ink_pixels"] = 0
                        except Exception:
                            result["error"] = traceback.format_exc()
                        finally:
                            application.quit()
                        return False

                    GLib.timeout_add(100, capture)
                except Exception:
                    result["error"] = traceback.format_exc()
                    application.quit()

            app.connect("activate", activate)
            app.run([])
        finally:
            graphics.Colors.mix = old_mix
            facttree_module.ActionRow = old_action_row
            locale.setlocale(locale.LC_TIME, old_locale)

        context = f"locale={locale_name}, screenshot={screenshot}"
        self.assertNotIn("error", result, f"{context}: {result.get('error')}")
        self.assertTrue(screenshot.is_file(), f"{context}: screenshot missing")
        png = screenshot.read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n", f"{context}: bad PNG header")
        png_width, png_height = struct.unpack(">II", png[16:24])
        self.assertEqual(
            (png_width, png_height),
            (result["width"], result["height"]),
            f"{context}: PNG dimensions mismatch",
        )

        self.assertIn(
            weekday,
            result["date_text"],
            f"{context}: weekday {weekday!r} missing from "
            f"{result['date_text']!r}",
        )
        self.assertIn(
            monthday,
            result["date_text"],
            f"{context}: month/day {monthday!r} missing from "
            f"{result['date_text']!r}",
        )
        self.assertIsNotNone(
            result["ink_bbox"],
            f"{context}: no localized date text pixels found in screenshot",
        )
        self.assertGreater(
            result["ink_pixels"],
            100,
            f"{context}: too few date label pixels rendered in screenshot",
        )
        self.assertGreaterEqual(
            result["date_layout_width"],
            result["date_text_width"],
            f"{context}: localized date does not fit the date label: "
            f"{result['date_text']!r} needs {result['date_text_width']}px, "
            f"label allocates {result['date_layout_width']}px",
        )
        self.assertGreaterEqual(
            result["activity_x"],
            result["time_width"] + 5,
            f"{context}: time column overlaps the activity column; "
            f"time width={result['time_width']}px, activity starts at "
            f"x={result['activity_x']}px",
        )


if __name__ == "__main__":
    unittest.main()
