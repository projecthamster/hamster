"""German-locale layout regression test for issue #756.

Renders a real FactTree on an X display (run under xvfb-run), saves a PNG
screenshot, and verifies that localized column widths fit their text.
"""

import locale
import os
import struct
import sys
import traceback
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gtk, Pango

from hamster.lib import datetime as dt
from hamster.lib import graphics
from hamster.lib.fact import Fact
from hamster.widgets.facttree import FactTree


DE_LOCALES = ("de_DE.UTF-8", "de_DE.utf8", "de_DE")


def _find_german_locale():
    original = locale.setlocale(locale.LC_TIME)
    for name in DE_LOCALES:
        try:
            locale.setlocale(locale.LC_TIME, name)
            return name
        except locale.Error:
            pass
        finally:
            locale.setlocale(locale.LC_TIME, original)
    return None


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


class TestIssue756GermanLocaleLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("DISPLAY"):
            raise unittest.SkipTest("needs an X display (run under xvfb-run)")
        cls.locale_name = _find_german_locale()
        if cls.locale_name is None:
            raise unittest.SkipTest("German locale (de_DE) is not installed")

    def test_german_columns_fit_localized_text(self):
        # 2026-12-17 is a Thursday; German %A is the long "Donnerstag".
        fact = Fact(
            activity="Locale layout test",
            category="Prüfung",
            start_time=dt.datetime(2026, 12, 17, 9, 0),
            end_time=dt.datetime(2026, 12, 17, 10, 0),
        )

        repo_root = Path(__file__).resolve().parent.parent
        artifact_dir = Path(
            os.environ.get("HAMSTER_TEST_ARTIFACT_DIR")
            or repo_root / "build" / "test-artifacts"
        )
        artifact_dir.mkdir(parents=True, exist_ok=True)
        screenshot = artifact_dir / "issue756_de_DE.png"

        old_locale = locale.setlocale(locale.LC_TIME)
        old_mix = graphics.Colors.mix
        result = {}

        try:
            graphics.Colors.mix = _opaque_mix
            app = Gtk.Application(
                application_id="org.gnome.Hamster.TestIssue756",
                flags=Gio.ApplicationFlags.NON_UNIQUE,
            )

            def activate(application):
                # GTK resets the C locale during startup; set it before drawing.
                locale.setlocale(locale.LC_TIME, self.locale_name)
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
                            result["error"] = "FactTree did not render in time"
                            application.quit()
                            return False
                        return True

                    try:
                        date_layout = tree.date_label.layout
                        tree.fact_row.set_fact(fact)

                        result.update(
                            {
                                "date_text": tree.date_label.text,
                                "date_text_width": date_layout.get_pixel_size()[0],
                                "date_layout_width": date_layout.get_width()
                                / Pango.SCALE,
                                "date_x": tree.date_label.x,
                                "time_width": tree.fact_row.time_label.layout.get_pixel_size()[0],
                                "activity_x": tree.fact_row.activity_label.x,
                                "width": tree.get_width(),
                                "height": tree.get_height(),
                            }
                        )

                        paintable = Gtk.WidgetPaintable.new(tree)
                        snapshot = Gtk.Snapshot()
                        paintable.snapshot(
                            snapshot, tree.get_width(), tree.get_height()
                        )
                        node = snapshot.to_node()
                        renderer = window.get_native().get_renderer()
                        texture = renderer.render_texture(
                            node,
                            Graphene.Rect().init(
                                0, 0, tree.get_width(), tree.get_height()
                            ),
                        )
                        texture.save_to_png(str(screenshot))

                        pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(screenshot))
                        width, height = pixbuf.get_width(), pixbuf.get_height()
                        rowstride = pixbuf.get_rowstride()
                        channels = pixbuf.get_n_channels()
                        pixels = pixbuf.get_pixels()

                        def rgb_at(x, y):
                            offset = y * rowstride + x * channels
                            return pixels[offset:offset + 3]

                        background = rgb_at(5, height - 10)
                        ink = []
                        for y in range(min(60, height)):
                            for x in range(105):
                                rgb = rgb_at(x, y)
                                if any(
                                    abs(rgb[channel] - background[channel]) > 20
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

            app.connect("activate", activate)
            app.run([])
        finally:
            graphics.Colors.mix = old_mix
            locale.setlocale(locale.LC_TIME, old_locale)

        self.assertNotIn("error", result, result.get("error"))
        self.assertTrue(screenshot.is_file(), f"screenshot missing: {screenshot}")
        png = screenshot.read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        png_width, png_height = struct.unpack(">II", png[16:24])
        self.assertEqual((png_width, png_height), (result["width"], result["height"]))

        self.assertIn("Donnerstag", result["date_text"])
        self.assertIn("Dez 17", result["date_text"])
        self.assertIsNotNone(
            result["ink_bbox"],
            f"no localized date text pixels found in screenshot: {screenshot}",
        )
        self.assertGreater(
            result["ink_pixels"],
            100,
            f"too few date label pixels rendered in screenshot: {screenshot}",
        )
        self.assertGreaterEqual(
            result["date_layout_width"],
            result["date_text_width"],
            "German weekday does not fit the date label: "
            f"{result['date_text']!r} needs {result['date_text_width']}px, "
            f"label allocates {result['date_layout_width']}px; "
            f"screenshot: {screenshot}",
        )
        self.assertGreaterEqual(
            result["activity_x"],
            result["time_width"] + 5,
            "Time column overlaps the activity column; "
            f"time width={result['time_width']}px, activity starts at "
            f"x={result['activity_x']}px; screenshot: {screenshot}",
        )


if __name__ == "__main__":
    unittest.main()
