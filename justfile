set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

flatpak_manifest := "data/org.gnome.Hamster.flatpak.yml"
flatpak_build := "build/flatpak/app"
flatpak_repo := "build/flatpak/repo"
flatpak_bundle := "build/flatpak/Hamster.flatpak"
app_id := "org.gnome.Hamster"
runtime_repo := "https://flathub.org/repo/flathub.flatpakrepo"

default:
    @just --list

build:
    ./waf configure build

test:
    mkdir -p build/test-schemas
    cp data/org.gnome.hamster.gschema.xml build/test-schemas/
    glib-compile-schemas build/test-schemas
    GSETTINGS_SCHEMA_DIR="$PWD/build/test-schemas" python3 -m unittest

lint:
    flake8 src tests --count --show-source --statistics

_flatpak-setup:
    flatpak remote-add --user --if-not-exists --from flathub {{runtime_repo}}

# Flatpak Builder keeps its cache separately, so cleaning the app directory
# still allows unchanged dependencies to be reused.
flatpak-build: _flatpak-setup
    flatpak-builder --force-clean --user --install-deps-from=flathub --assumeyes --repo={{flatpak_repo}} {{flatpak_build}} {{flatpak_manifest}}

flatpak-rebuild: _flatpak-setup
    flatpak-builder --force-clean --disable-cache --user --install-deps-from=flathub --assumeyes --repo={{flatpak_repo}} {{flatpak_build}} {{flatpak_manifest}}

flatpak-run: flatpak-build
    flatpak-builder --run {{flatpak_build}} {{flatpak_manifest}} hamster

flatpak-test: flatpak-build
    xvfb-run -a dbus-launch flatpak-builder --run {{flatpak_build}} {{flatpak_manifest}} python3 -m unittest

flatpak-bundle: flatpak-build
    flatpak build-bundle --runtime-repo={{runtime_repo}} {{flatpak_repo}} {{flatpak_bundle}} {{app_id}}

# macOS release bundle (docs/macos-dmg-release.md).
# Defaults reproduce the local MacPorts build; override for Homebrew:
#   PREFIX="$(brew --prefix)" PYTHON_VERSION=3.14 just macos-bundle
PREFIX := env_var_or_default("PREFIX", "/opt/local")
PYTHON_VERSION := env_var_or_default("PYTHON_VERSION", "3.12")
APP := env_var_or_default("APP", "build/macos/Hamster.app")
IDENTITY := env_var_or_default("IDENTITY", "-")
VERSION := env_var_or_default("VERSION", "3.0.3-dev")

# Collect runtime dependencies and staged Hamster into Hamster.app.
macos-bundle:
    .venv/bin/python maintenance/macos-bundle/collect.py --prefix "{{PREFIX}}" --python-version "{{PYTHON_VERSION}}" --app "{{APP}}"

# Sign Hamster.app inside-out with the hardened runtime (ad-hoc by default;
# pass IDENTITY="Developer ID Application: ..." when available).
macos-sign:
    .venv/bin/python maintenance/macos-bundle/sign.py --app "{{APP}}" --hardened --identity "{{IDENTITY}}"

# Build Hamster-<VERSION>-arm64.dmg from the signed Hamster.app.
macos-dmg:
    .venv/bin/python maintenance/macos-bundle/dmg.py --app "{{APP}}" --version "{{VERSION}}" --identity "{{IDENTITY}}"

_macos-release-check:
    .venv/bin/python maintenance/release.py check "{{VERSION}}"

# Check release metadata (NEWS.md/VERSION), then bundle, sign and build the DMG.
# Usage: just VERSION=3.0.4 macos-release   (or: VERSION=3.0.4 just macos-release)
macos-release: _macos-release-check macos-bundle macos-sign macos-dmg
