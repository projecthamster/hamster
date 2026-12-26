"""Tests for running from source without an installed GSettings schema."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hamster.lib import schemas


class TestSourceSchema(unittest.TestCase):

    def test_source_data_dir_contains_schema(self):
        data_dir = schemas.source_data_dir()
        self.assertTrue((data_dir / schemas.SCHEMA_FILE).is_file())
        self.assertEqual(data_dir.name, "data")

    def test_existing_env_is_not_overwritten(self):
        with mock.patch.dict(os.environ, {"GSETTINGS_SCHEMA_DIR": "/already/set"},
                             clear=True):
            with mock.patch.object(schemas.subprocess, "run") as run:
                schemas.setup_source_schema()
            self.assertEqual(os.environ["GSETTINGS_SCHEMA_DIR"], "/already/set")
            run.assert_not_called()

    def test_compiles_and_sets_env(self):
        data_dir = str(schemas.source_data_dir())
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(schemas.shutil, "which",
                                   return_value="/usr/bin/glib-compile-schemas"):
                with mock.patch.object(schemas.subprocess, "run") as run:
                    schemas.setup_source_schema()
            run.assert_called_once()
            cmd = run.call_args[0][0]
            kwargs = run.call_args[1]
            self.assertEqual(cmd, ["/usr/bin/glib-compile-schemas", data_dir])
            self.assertTrue(kwargs.get("check"))
            self.assertTrue(kwargs.get("capture_output"))
            self.assertTrue(kwargs.get("text"))
            self.assertEqual(kwargs.get("timeout"), 30)
            self.assertEqual(os.environ["GSETTINGS_SCHEMA_DIR"], data_dir)

    def test_missing_compiler_warns_and_leaves_env_unset(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(schemas.shutil, "which", return_value=None):
                with self.assertWarns(UserWarning):
                    schemas.setup_source_schema()
            self.assertNotIn("GSETTINGS_SCHEMA_DIR", os.environ)

    def test_missing_schema_file_warns_and_leaves_env_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch.object(schemas, "source_data_dir",
                                       return_value=Path(tmp)):
                    with self.assertWarns(UserWarning):
                        schemas.setup_source_schema()
                self.assertNotIn("GSETTINGS_SCHEMA_DIR", os.environ)

    def test_compile_failure_warns_and_leaves_env_unset(self):
        error = subprocess.CalledProcessError(
            1, "glib-compile-schemas", stderr="bad schema")
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(schemas.shutil, "which",
                                   return_value="/usr/bin/glib-compile-schemas"):
                with mock.patch.object(schemas.subprocess, "run",
                                       side_effect=error):
                    with self.assertWarns(UserWarning):
                        schemas.setup_source_schema()
            self.assertNotIn("GSETTINGS_SCHEMA_DIR", os.environ)

    def test_installed_run_does_not_setup_source_schema(self):
        src = str(Path(__file__).resolve().parent.parent / "src")
        script = "\n".join([
            "import os, sys, types",
            "sys.path.insert(0, {!r})".format(src),
            "version = types.ModuleType('hamster.version')",
            "version.get_version = lambda: ('test', True)",
            "sys.modules['hamster.version'] = version",
            "schemas = types.ModuleType('hamster.lib.schemas')",
            "def fail():",
            "    raise AssertionError('setup_source_schema called when installed')",
            "schemas.setup_source_schema = fail",
            "sys.modules['hamster.lib.schemas'] = schemas",
            "os.environ.pop('GSETTINGS_SCHEMA_DIR', None)",
            "import hamster",
            "assert hamster.installed is True",
            "assert 'GSETTINGS_SCHEMA_DIR' not in os.environ",
        ])
        env = os.environ.copy()
        env.pop("GSETTINGS_SCHEMA_DIR", None)
        result = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
