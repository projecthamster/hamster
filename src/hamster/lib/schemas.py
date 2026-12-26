# -*- coding: utf-8 -*-
"""GSettings schema support for running from a source checkout."""

import os
import shutil
import subprocess
import warnings
from pathlib import Path


SCHEMA_FILE = "org.gnome.hamster.gschema.xml"


def source_data_dir():
    """Return the data directory of the source checkout.

    Located relative to this module, not the current working directory:
    src/hamster/lib/schemas.py -> <root>/data
    """
    return Path(__file__).resolve().parents[3] / "data"


def setup_source_schema():
    """Compile the source schemas and set GSETTINGS_SCHEMA_DIR.

    Intended for uninstalled runs only. An already-set GSETTINGS_SCHEMA_DIR
    is left untouched. Never raises: warns and returns if the schemas cannot
    be compiled.
    """
    if "GSETTINGS_SCHEMA_DIR" in os.environ:
        return

    data_dir = source_data_dir()
    if not (data_dir / SCHEMA_FILE).is_file():
        warnings.warn(
            "Cannot find {} in {}; GSettings schema not available".format(
                SCHEMA_FILE, data_dir))
        return

    compiler = shutil.which("glib-compile-schemas")
    if not compiler:
        warnings.warn(
            "glib-compile-schemas not found; cannot compile the GSettings "
            "schema in {}".format(data_dir))
        return

    try:
        subprocess.run(
            [compiler, str(data_dir)],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        warnings.warn(
            "Failed to compile the GSettings schema in {}: {}".format(
                data_dir, detail.strip()))
        return

    os.environ["GSETTINGS_SCHEMA_DIR"] = str(data_dir)
