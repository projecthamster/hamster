"""Check local Flatpak recipes without installing runtimes or building the app."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class FlatpakWorkflowTests(unittest.TestCase):
    def test_ci_container_image_matches_manifest_runtime_version(self):
        manifest = (ROOT / "data" / "org.gnome.Hamster.flatpak.yml").read_text()
        match = re.search(
            r"^runtime-version:\s*['\"]?([^'\"\s]+)", manifest, re.MULTILINE
        )
        self.assertIsNotNone(match)
        expected = (
            "ghcr.io/flathub-infra/flatpak-github-actions:"
            "gnome-" + match.group(1)
        )
        for name in ("testing.yml", "release.yml"):
            with self.subTest(workflow=name):
                workflow = (ROOT / ".github" / "workflows" / name).read_text()
                self.assertIn("image: " + expected, workflow)


@unittest.skipUnless(shutil.which("just"), "just is not installed")
class FlatpakRecipeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.log = self.directory / "commands"
        for command in ("flatpak", "flatpak-builder"):
            script = self.directory / command
            script.write_text(
                '#!/bin/sh\n'
                'printf "%s\\n" "' + command + ' $*" >> "$FLATPAK_TEST_LOG"\n'
                'if [ "' + command + '" = flatpak ] && '
                '[ "${FLATPAK_TEST_FAIL_REMOTE:-}" = 1 ]; then exit 1; fi\n'
            )
            script.chmod(0o755)
        self.env = os.environ.copy()
        self.env["PATH"] = str(self.directory) + os.pathsep + self.env["PATH"]
        self.env["FLATPAK_TEST_LOG"] = str(self.log)

    def run_recipe(self, recipe):
        return subprocess.run(
            ["just", "--justfile", str(ROOT / "justfile"), recipe],
            cwd=ROOT, env=self.env, capture_output=True, text=True,
        )

    def test_build_and_rebuild_install_manifest_dependencies(self):
        for recipe in ("flatpak-build", "flatpak-rebuild"):
            with self.subTest(recipe=recipe):
                self.log.unlink(missing_ok=True)
                result = self.run_recipe(recipe)
                self.assertEqual(result.returncode, 0, result.stderr)
                remote, build = self.log.read_text().splitlines()
                self.assertEqual(
                    remote,
                    "flatpak remote-add --user --if-not-exists --from flathub "
                    "https://flathub.org/repo/flathub.flatpakrepo",
                )
                self.assertIn("--user --install-deps-from=flathub --assumeyes", build)
                self.assertIn("--force-clean", build)
                self.assertIn(
                    "--repo=build/flatpak/repo build/flatpak/app "
                    "data/org.gnome.Hamster.flatpak.yml", build,
                )
                self.assertEqual("--disable-cache" in build, recipe == "flatpak-rebuild")

    def test_run_and_bundle_use_separate_build_and_repository(self):
        for recipe, expected in (
            ("flatpak-run", "flatpak-builder --run build/flatpak/app "
             "data/org.gnome.Hamster.flatpak.yml hamster"),
            ("flatpak-bundle", "flatpak build-bundle "
             "--runtime-repo=https://flathub.org/repo/flathub.flatpakrepo "
             "build/flatpak/repo build/flatpak/Hamster.flatpak org.gnome.Hamster"),
        ):
            with self.subTest(recipe=recipe):
                self.log.unlink(missing_ok=True)
                result = self.run_recipe(recipe)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.log.read_text().splitlines()[-1], expected)

    def test_remote_failure_stops_build(self):
        self.env["FLATPAK_TEST_FAIL_REMOTE"] = "1"
        result = self.run_recipe("flatpak-build")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
