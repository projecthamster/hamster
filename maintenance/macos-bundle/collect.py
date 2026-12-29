#!/usr/bin/env python3
"""Collect runtime dependencies for a self-contained Hamster.app (macOS).

Milestone M1 of docs/macos-dmg-release.md.  Given a package-manager prefix
(MacPorts ``/opt/local`` locally, Homebrew in CI) and an application bundle
path, this script:

  * extracts a relocatable CPython (python-build-standalone) into
    ``Contents/Resources/python``;
  * walks ``otool -L`` recursively from the GTK4/GLib/Pango/Cairo/D-Bus/dconf
    closure, the Python extension modules (``gi``, ``cairo``, ``dbus``) and
    the helper executables, copies everything into ``Contents/Resources/lib``
    and rewrites install names/ids to bundle-relative ``@loader_path/...``
    paths;
  * copies the pure-Python parts of ``gi``, ``cairo`` and ``dbus`` into the
    bundled Python's site-packages, and prunes provably unused stdlib parts
    (Tk/Tcl, pip/ensurepip; linked X11/ICU stay);
  * stages the hamster package with a waf install into ``Contents/Resources``
    (``defs.DATA_DIR`` is overridden at runtime via ``HAMSTER_DATA_DIR``);
  * recompiles the typelib closure from GIR with ``@loader_path`` shared
    library paths; compiles GSettings schemas; copies Adwaita + hicolor
    icons, locale ``.mo``, ``.ui``/DB template/report template/art; bundles
    the pixbuf loaders, the GIO dconf module, ``dbus-daemon``,
    ``dbus-send`` and ``dconf-service``;
  * generates ``Resources/<lang>.lproj/InfoPlist.strings`` for the languages
    in ``po/LINGUAS`` so AppKit localizes its native panels (NSSavePanel);
  * writes *templates* (``@RES@``/``@RUNTIME@`` placeholders) for the private
    bus session.conf, the D-Bus service files and ``loaders.cache`` so the
    signed bundle stays immutable and relocatable; the launcher renders them
    under ``$XDG_RUNTIME_DIR`` at every start;
  * writes Info.plist, the app icon and a shell launcher that sets the
    environment (including ``HAMSTER_DATA_DIR``), manages the private session
    bus and runs the GUI.

Signing is done separately by ``sign.py``; this script applies a plain ad-hoc
signature to every Mach-O it rewrites because arm64 dyld requires one, and
signs the outer bundle.

Usage (run with the project venv interpreter, which can import gi/cairo/dbus):

    .venv/bin/python maintenance/macos-bundle/collect.py \
        --prefix /opt/local \
        --python-version 3.12 \
        --app build/macos/Hamster.app

``--python-version`` selects the bundle CPython (3.12 on MacPorts locally,
3.14 in CI/Homebrew) and must match the Python ABI the ``gi``/``cairo``
extensions were built for.  The matching python-build-standalone archive is
looked up in ``build/macos/`` unless ``--python-archive`` is given.
"""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Libraries that seed the closure.  Versioned/symlinked names are resolved to
# their real file; the recursive otool walk pulls in everything else.
LIB_SEEDS = [
    "libgtk-4.1.dylib",
    "libglib-2.0.dylib",
    "libgobject-2.0.dylib",
    "libgio-2.0.dylib",
    "libgmodule-2.0.dylib",
    "libgirepository-2.0.dylib",
    "libpango-1.0.dylib",
    "libpangocairo-1.0.dylib",
    "libcairo.dylib",
    "libcairo-gobject.dylib",
    "libgdk_pixbuf-2.0.dylib",
    "libgraphene-1.0.dylib",
    "libepoxy.dylib",
    "libharfbuzz.dylib",
    "libharfbuzz-gobject.dylib",
    "libfribidi.dylib",
    "librsvg-2.dylib",
    "libintl.dylib",
    "libdbus-1.dylib",
    "libdconf.dylib",
    "libffi.dylib",
    "libpcre2-8.dylib",
    "libpng16.dylib",
    "libjpeg.dylib",
    "libtiff.dylib",
]

# Typelibs copied into Contents/Resources/girepository-1.0.  X11/Atk/Vulkan/
# Gtk3/DBusGI typelibs are intentionally excluded.
TYPELIBS = [
    "GLib-2.0.typelib",
    "GObject-2.0.typelib",
    "Gio-2.0.typelib",
    "GModule-2.0.typelib",
    "GLibUnix-2.0.typelib",
    "GioUnix-2.0.typelib",
    "Gtk-4.0.typelib",
    "Gdk-4.0.typelib",
    "GdkMacos-4.0.typelib",
    "Gsk-4.0.typelib",
    "Pango-1.0.typelib",
    "PangoCairo-1.0.typelib",
    "PangoFT2-1.0.typelib",
    "PangoFc-1.0.typelib",
    "GdkPixbuf-2.0.typelib",
    "Graphene-1.0.typelib",
    "HarfBuzz-0.0.typelib",
    "cairo-1.0.typelib",
    "Rsvg-2.0.typelib",
    "GIRepository-2.0.typelib",
    # dependency closure pulled in by HarfBuzz/PangoFT2/PangoFc
    "freetype2-2.0.typelib",
    "fontconfig-2.0.typelib",
]

# gdk-pixbuf loaders to bundle.  HEIF is skipped (large libheif closure).
PIXBUF_LOADERS = [
    "libpixbufloader-ani.so",
    "libpixbufloader-bmp.so",
    "libpixbufloader-gif.so",
    "libpixbufloader-icns.so",
    "libpixbufloader-ico.so",
    "libpixbufloader-pnm.so",
    "libpixbufloader-qtif.so",
    "libpixbufloader-svg.so",
    "libpixbufloader-tga.so",
    "libpixbufloader-tiff.so",
    "libpixbufloader-xbm.so",
    "libpixbufloader-xpm.so",
]

SYSTEM_PREFIXES = ("/usr/lib/", "/System/", "/Library/Apple/")

# python-build-standalone release used for the relocatable CPython runtime.
# The bundle CPython must match the Python ABI of the gi/cairo extensions of
# the package manager: MacPorts' py312-* locally, Homebrew's python@3.14 in CI.
PBS_TAG = "20261215"
PBS_PYTHON_PATCH = {
    "3.12": "3.12.16",
    "3.14": "3.14.11",
}
PBS_SHA256 = {
    "3.12.16": "8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4",
    "3.14.11": "1484d8e95022ead98930a7adb668a33f318c23e99ac148b416d8b9c31f37fcd9",
}


def pbs_asset_name(python_version):
    return "cpython-{}+{}-aarch64-apple-darwin-install_only.tar.gz".format(
        PBS_PYTHON_PATCH[python_version], PBS_TAG)


def pbs_asset_url(python_version):
    # '+' in the version must be percent-encoded in the download URL.
    return ("https://github.com/astral-sh/python-build-standalone/"
            "releases/download/{}/{}").format(
                PBS_TAG, pbs_asset_name(python_version).replace("+", "%2B"))


def normalize_python_version(value):
    for minor, patch in PBS_PYTHON_PATCH.items():
        if value in (minor, patch):
            return minor
    raise ValueError("unsupported Python version {!r} (supported: {})".format(
        value, ", ".join(sorted(PBS_PYTHON_PATCH))))


def python_version_arg(value):
    try:
        return normalize_python_version(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc))

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key><string>en</string>
    <key>CFBundleDisplayName</key><string>Hamster</string>
    <key>CFBundleExecutable</key><string>Hamster</string>
    <key>CFBundleIconFile</key><string>Hamster</string>
    <key>CFBundleIdentifier</key><string>org.gnome.Hamster</string>
    <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
    <key>CFBundleName</key><string>Hamster</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>{version}</string>
    <key>CFBundleVersion</key><string>{version}</string>
    <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
    <key>LSMinimumSystemVersion</key><string>27.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSPrincipalClass</key><string>NSApplication</string>
</dict>
</plist>
"""

LAUNCHER = r"""#!/bin/sh
# Hamster.app launcher: resolves the bundle relative to itself, renders the
# runtime configuration under $XDG_RUNTIME_DIR (the signed bundle is never
# modified), starts or reuses the private D-Bus session bus and runs the
# bundled hamster CLI.
set -u

# Resolve symlinks before locating the bundle: the launcher is commonly
# installed on PATH as a symlink (e.g. ~/.local/bin/hamster), and $0 would
# otherwise point at the symlink's directory instead of Contents/MacOS.
SELF=$0
case $SELF in
    */*) ;;
    *) SELF=$(command -v "$SELF" 2>/dev/null || printf '%s' "$SELF") ;;
esac
_n=0
while [ -L "$SELF" ] && [ "$_n" -lt 40 ]; do
    _link=$(readlink "$SELF")
    case $_link in
        /*) SELF=$_link ;;
        *) SELF=$(dirname "$SELF")/$_link ;;
    esac
    _n=$((_n + 1))
done
HERE=$(cd "$(dirname "$SELF")" && pwd)
CONTENTS=$(cd "$HERE/.." && pwd)
RES="$CONTENTS/Resources"
RUNTIME="$HOME/Library/Caches/org.gnome.Hamster/run"

export GI_TYPELIB_PATH="$RES/girepository-1.0"
export GIO_MODULE_DIR="$RES/lib/gio/modules"
export GSETTINGS_SCHEMA_DIR="$RES/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$RES/share"
export GTK_EXE_PREFIX="$RES"
export GTK_DATA_PREFIX="$RES"
export HAMSTER_DATA_DIR="$RES/share"
export XDG_RUNTIME_DIR="$RUNTIME"
export PATH="$RES/python/bin:$RES/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONNOUSERSITE=1
# Never let Python write __pycache__ inside the signed bundle: new files
# invalidate the code signature ("a sealed resource is missing or invalid").
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH PYTHONHOME

# Follow the macOS light/dark appearance.  GTK4's Quartz backend does not
# map NSAppearance to GtkSettings (gtk-interface-color-scheme is unsupported
# there), so Adwaita never switches to dark on its own; GTK_THEME is applied
# when the theme is loaded at launch (not live) and is the reliable lever.
# Respect an explicit GTK_THEME override from the user.
if [ -z "${GTK_THEME-}" ] && \
        [ "$(defaults read -g AppleInterfaceStyle 2>/dev/null)" = "Dark" ]; then
    export GTK_THEME=Adwaita:dark
fi

# Follow the macOS system language.  Apps launched from Finder/Dock get no
# LANG/LC_ALL/LANGUAGE environment, so gettext (env-driven) would always fall
# back to English; macOS stores the user's languages in NSUserDefaults
# (AppleLanguages, e.g. "de-DE").  GTK/gettext read the locale environment and
# Gtk.init() activates it, so bridge it here.  Respect explicit overrides.
if [ -z "${LANGUAGE-}" ] && [ -z "${LANG-}" ] && [ -z "${LC_ALL-}" ]; then
    _apple_lang=$(defaults read -g AppleLanguages 2>/dev/null \
        | sed -n 's/^[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)
    if [ -n "$_apple_lang" ]; then
        _locale=$(printf '%s' "$_apple_lang" | tr '-' '_')
        export LANG="$_locale.UTF-8"
        export LANGUAGE="$_locale"
    fi
fi

mkdir -p "$RUNTIME/bin" "$RUNTIME/dbus-1/services"
chmod 700 "$RUNTIME"

# --- runtime-only configuration (signed bundle stays immutable) -----------

quote_sq() {
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

write_wrapper() {
    _dest=$1
    shift
    _tmp="$_dest.tmp.$$"
    {
        printf '#!/bin/sh\nexec'
        for _arg in "$@"; do
            printf ' %s' "$_arg"
        done
        printf ' "$@"\n'
    } > "$_tmp"
    chmod 755 "$_tmp"
    mv -f "$_tmp" "$_dest"
}

# Every bundled Python process is invoked through a symlink in Contents/MacOS
# (created by collect.py).  NSBundle only resolves the main bundle to
# Hamster.app when the running executable lives in Contents/MacOS; AppKit then
# reads the bundle's CFBundleName and its Resources/<lang>.lproj localizations,
# which localizes the native Window menu and standard panels (NSSavePanel).
# Running Resources/python/bin/pythonX.Y directly leaves mainBundle at
# python/bin, so those stay English, the app menu is named "python3.x", and
# macOS treats the process as a separate unbundled app: the D-Bus services
# then get their own "python3.x" Dock icon next to Hamster.  The symlink is
# the same, already-signed interpreter, so GUI and services all use it.
GUI_PYTHON_Q=$(quote_sq "$CONTENTS/MacOS/python3.12")
write_wrapper "$RUNTIME/bin/hamster" "$GUI_PYTHON_Q" "$(quote_sq "$RES/bin/hamster")"
write_wrapper "$RUNTIME/bin/hamster-service" "$GUI_PYTHON_Q" \
    "$(quote_sq "$RES/libexec/hamster/hamster-service")"
write_wrapper "$RUNTIME/bin/hamster-windows-service" "$GUI_PYTHON_Q" \
    "$(quote_sq "$RES/libexec/hamster/hamster-windows-service")"
write_wrapper "$RUNTIME/bin/hamster-gui-service" "$GUI_PYTHON_Q" \
    "$(quote_sq "$RES/bin/hamster")" "'--gapplication-service'"
write_wrapper "$RUNTIME/bin/dconf-service" "$(quote_sq "$RES/bin/dconf-service")"

render_template() {
    _src=$1
    _dst=$2
    _tmp="$_dst.tmp.$$"
    : > "$_tmp"
    while IFS= read -r _line || [ -n "$_line" ]; do
        _line=${_line//@RES@/$RES}
        _line=${_line//@RUNTIME@/$RUNTIME}
        printf '%s\n' "$_line" >> "$_tmp"
    done < "$_src"
    mv -f "$_tmp" "$_dst"
}

render_template "$RES/etc/dbus-1/session.conf.in" "$RUNTIME/dbus-1/session.conf"
for _svc in "$RES/share/dbus-1/services/"*.service.in; do
    [ -e "$_svc" ] || continue
    _base=${_svc##*/}
    render_template "$_svc" "$RUNTIME/dbus-1/services/${_base%.in}"
done
render_template "$RES/lib/gdk-pixbuf-2.0/loaders.cache.in" "$RUNTIME/loaders.cache"
export GDK_PIXBUF_MODULE_FILE="$RUNTIME/loaders.cache"

# --- private session bus ---------------------------------------------------

# D-Bus address values must percent-escape every byte outside
# [A-Za-z0-9_./-]: a space in $HOME (or in any other path component)
# would otherwise yield "character ' ' should have been escaped".
dbus_escape_value() {
    printf '%s' "$1" | od -An -tx1 -v | LC_ALL=C awk '
    BEGIN { safe = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./-" }
    {
        for (i = 1; i <= NF; i++) {
            h = $i
            hi = index("0123456789abcdef", substr(h, 1, 1)) - 1
            lo = index("0123456789abcdef", substr(h, 2, 1)) - 1
            n = hi * 16 + lo
            c = sprintf("%c", n)
            if (index(safe, c) > 0) printf "%s", c
            else printf "%%%02X", n
        }
    }'
}

BUS_SOCKET="$RUNTIME/bus"
BUS_PIDFILE="$RUNTIME/bus.pid"
BUS_SOCKET_ESCAPED=$(dbus_escape_value "$BUS_SOCKET")
export DBUS_SESSION_BUS_ADDRESS="unix:path=$BUS_SOCKET_ESCAPED"

bus_alive() {
    "$RES/bin/dbus-send" --session --print-reply --reply-timeout=1000 \
        --dest=org.freedesktop.DBus /org/freedesktop/DBus \
        org.freedesktop.DBus.ListNames >/dev/null 2>&1
}

stop_private_bus() {
    pid=""
    if [ -f "$BUS_PIDFILE" ]; then
        pid=$(head -n 1 "$BUS_PIDFILE" 2>/dev/null | tr -dc '0-9')
    fi
    if [ -z "$pid" ] || ! /bin/ps -ww -p "$pid" -o command= 2>/dev/null \
            | grep -Fq "$RUNTIME/dbus-1/session.conf"; then
        # PID file missing or stale: locate the private daemon by its
        # unique runtime config path.
        pid=$(/bin/ps -axww -o pid=,command= 2>/dev/null \
            | awk -v cfg="$RUNTIME/dbus-1/session.conf" '
                index($0, "dbus-daemon") && index($0, cfg) { print $1; exit }')
    fi
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null || true
        i=0
        while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 50 ]; do
            sleep 0.1
            i=$((i + 1))
        done
        kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$BUS_SOCKET" "$BUS_PIDFILE"
}

IS_EXIT_ALL=0
for _arg in "$@"; do
    if [ "$_arg" = "--exit-all" ]; then
        IS_EXIT_ALL=1
    fi
done

if [ "$IS_EXIT_ALL" = 1 ] && ! bus_alive; then
    # Nothing is running on the private bus, so there is no Hamster
    # instance to stop: exit without starting dbus-daemon.
    rm -f "$BUS_SOCKET" "$BUS_PIDFILE"
    exit 0
fi

BUS_PID=""

if bus_alive; then
    echo "hamster-launcher: reusing live private bus at $DBUS_SESSION_BUS_ADDRESS" \
        >>"$RUNTIME/launcher.log"
else
    # Stale socket or no bus: clean up and start a new private bus.
    rm -f "$BUS_SOCKET" "$BUS_PIDFILE"
    if ! "$RES/bin/dbus-daemon" --config-file="$RUNTIME/dbus-1/session.conf" \
            --fork --print-pid \
            >"$BUS_PIDFILE" 2>"$RUNTIME/launcher.log"; then
        echo "hamster-launcher: failed to start private dbus-daemon" >&2
        cat "$RUNTIME/launcher.log" >&2
        exit 1
    fi
    BUS_PID=$(head -n 1 "$BUS_PIDFILE" | tr -dc '0-9')
    echo "hamster-launcher: started private bus pid=$BUS_PID at $DBUS_SESSION_BUS_ADDRESS" \
        >>"$RUNTIME/launcher.log"
fi

# The bus is deliberately left running when the launcher exits: closing the
# overview must not take down the D-Bus services, so CLI commands keep
# working without the GUI.  The next launch reuses the live bus; after a
# reboot the stale socket fails bus_alive and is replaced.  `--exit-all` is
# the exception: after the CLI quits the GUI and services, stop the private
# bus too.
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "$#" -eq 0 ]; then
    set -- overview
fi

"$CONTENTS/MacOS/python3.12" "$RES/bin/hamster" "$@"
status=$?
if [ "$IS_EXIT_ALL" = 1 ]; then
    stop_private_bus
fi
exit "$status"
"""


# Written to the bundled site-packages before signing (it is a sealed bundle
# resource).  python-build-standalone CPython lacks gettext in _locale, so
# locale.bindtextdomain/textdomain are absent and i18n.py's hasattr guards
# skip setting the C-level text domain that glib/GtkBuilder uses to translate
# translatable .ui strings (Python-level gettext still works).  When those
# symbols are missing and HAMSTER_DATA_DIR is set, load the bundled libintl
# via ctypes and bind the 'hamster' domain to the bundle's locale directory.
# Failures are swallowed so startup can never be broken by this shim.
SITECUSTOMIZE = r'''"""Bundle-only C text-domain shim for GtkBuilder translations.

The bundled python-build-standalone CPython is built without gettext in
_locale, so locale.bindtextdomain/textdomain are absent and
hamster.lib.i18n's hasattr guards skip setting the C-level text domain.
Python-level gettext (_()) still translates from the bundled .mo files, but
GtkBuilder translates translatable .ui strings through glib/gettext, which
uses the C text domain; without this shim those strings stay English.
"""
import locale
import os

if not hasattr(locale, "bindtextdomain"):
    _data_dir = os.environ.get("HAMSTER_DATA_DIR")
    if _data_dir:
        try:
            import ctypes
            from pathlib import Path

            # site-packages -> pythonX.Y -> lib -> python -> Resources
            _resources = Path(__file__).resolve().parents[4]
            _libs = sorted((_resources / "lib").glob("libintl*.dylib"))
            if _libs:
                _intl = ctypes.CDLL(str(_libs[0]))
                _locale_dir = os.fsencode(os.path.realpath(
                    os.path.join(_data_dir, "locale")))
                _intl.bindtextdomain(b"hamster", _locale_dir)
                _intl.bind_textdomain_codeset(b"hamster", b"UTF-8")
                _intl.textdomain(b"hamster")
        except Exception:
            pass
'''


def run(cmd, **kwargs):
    """Run a command, printing it on failure."""
    try:
        # errors="replace": `file -b` on some .mo catalogs (e.g. bn_IN,
        # dz) echoes a truncated UTF-8 header string; never crash on that.
        return subprocess.run(cmd, check=True, text=True, errors="replace",
                              capture_output=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write("command failed: {}\n".format(" ".join(map(str, cmd))))
        if exc.stdout:
            sys.stderr.write(exc.stdout)
        if exc.stderr:
            sys.stderr.write(exc.stderr)
        raise


def is_macho(path):
    out = run(["file", "-b", str(path)]).stdout
    return "Mach-O" in out


def otool_l(path):
    """Return the list of library paths in the LC_LOAD_DYLIB commands.

    For dylibs/bundles otool -L includes the install name (LC_ID_DYLIB) as
    the first entry; it is not an external dependency and is dropped.
    """
    out = run(["otool", "-L", str(path)]).stdout
    deps = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        # strip the trailing "(compatibility version ...)"
        deps.append(re.split(r"\s+\(compatibility version", line, maxsplit=1)[0])
    install_id = otool_d(path)
    if install_id and deps and deps[0] == install_id:
        deps = deps[1:]
    return deps


def otool_d(path):
    """Return the install name (LC_ID_DYLIB) or None for executables."""
    out = run(["otool", "-D", str(path)]).stdout
    lines = [ln.strip() for ln in out.splitlines()[1:] if ln.strip()]
    return lines[0] if lines else None


def ensure_venv_reexec():
    """Re-exec with the project venv if dbus-python is not importable."""
    if importlib.util.find_spec("dbus") is not None:
        return
    python_version = "3.12"
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg == "--python-version" and i + 1 < len(argv):
            python_version = argv[i + 1]
            break
        if arg.startswith("--python-version="):
            python_version = arg.split("=", 1)[1]
            break
    try:
        python_version = normalize_python_version(python_version)
    except ValueError:
        pass
    venv_py = REPO_ROOT / ".venv" / "bin" / ("python" + python_version)
    if venv_py.exists() and Path(sys.executable).resolve() != venv_py.resolve():
        os.execv(str(venv_py), [str(venv_py), __file__] + sys.argv[1:])


class Collector:
    def __init__(self, prefix, app, python_archive, repo, sign=True, prune=True,
                 python_version="3.12"):
        self.prefix = Path(prefix).resolve()
        self.prefix_str = str(Path(prefix))
        self.app = Path(app).resolve()
        self.prune_enabled = prune
        self.python_version = normalize_python_version(python_version)
        self.python_abi = self.python_version.replace(".", "")
        self.contents = self.app / "Contents"
        self.resources = self.contents / "Resources"
        self.libdir = self.resources / "lib"
        self.pythondir = self.resources / "python"
        self.sitepackages = (self.pythondir / "lib"
                             / ("python" + self.python_version)
                             / "site-packages")
        self.repo = Path(repo).resolve()
        if python_archive is None:
            candidate = (self.repo / "build" / "macos"
                         / pbs_asset_name(self.python_version))
            if candidate.exists():
                python_archive = candidate
        self.python_archive = Path(python_archive).resolve() if python_archive else None
        self.sign = sign

        # bundle Mach-O entries: dest path -> dict(src, kind)
        self.entries = {}
        # source realpath -> bundle leaf name in Resources/lib
        self.real_to_name = {}
        # old dependency path string -> bundle leaf name in Resources/lib
        self.dep_map = {}
        # dest -> list of old dependency strings (before rewriting)
        self.old_deps = {}
        self.warnings = []

    # ---- discovery/copy -------------------------------------------------

    def bundle_lib_name(self, old_dep):
        if old_dep in self.dep_map:
            return self.dep_map[old_dep]
        src = Path(old_dep)
        if not src.exists():
            raise RuntimeError("dependency does not exist: {}".format(old_dep))
        real = src.resolve()
        if real in self.real_to_name:
            name = self.real_to_name[real]
        else:
            name = real.name
            for other_real, other_name in self.real_to_name.items():
                if other_name == name and other_real != real:
                    raise RuntimeError(
                        "bundle name collision for {}: {} and {}".format(
                            name, other_real, real))
            self.real_to_name[real] = name
            self.add_entry(real, self.libdir / name, "lib")
        self.dep_map[old_dep] = name
        return name

    def add_entry(self, src, dest, kind):
        dest = Path(dest)
        if dest in self.entries:
            return
        src = Path(src).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        os.chmod(dest, 0o755)
        self.entries[dest] = {"src": src, "kind": kind}

        if not is_macho(dest):
            return

        dups = otool_l(dest)
        self.old_deps[dest] = dups
        for dep in dups:
            if dep.startswith("@") or dep.startswith(SYSTEM_PREFIXES):
                continue
            if self.is_under_prefix(dep):
                self.bundle_lib_name(dep)
            else:
                raise RuntimeError(
                    "unexpected external dependency in {}: {}".format(dest, dep))

    def is_under_prefix(self, path):
        vals = (self.prefix_str.rstrip("/") + "/",
                str(self.prefix).rstrip("/") + "/")
        return path.startswith(vals)

    def loader_prefix(self, dest):
        """@loader_path-relative prefix pointing at Resources/lib."""
        rel = os.path.relpath(self.libdir, start=dest.parent)
        if rel == ".":
            return "@loader_path"
        return "@loader_path/" + Path(rel).as_posix()

    def rewrite_all(self):
        for dest, info in self.entries.items():
            kind = info["kind"]
            prefix = self.loader_prefix(dest)
            cmds = []
            old_id = otool_d(dest)
            if kind != "exe" and old_id is not None:
                new_id = "@loader_path/" + dest.name
                cmds.append(["-id", new_id])
            for old in self.old_deps.get(dest, []):
                if old.startswith("@") or old.startswith(SYSTEM_PREFIXES):
                    continue
                name = self.dep_map[old]
                new = prefix + "/" + name
                if new != old:
                    cmds.append(["-change", old, new])
            if cmds:
                flat = []
                for c in cmds:
                    flat.extend(c)
                run(["install_name_tool"] + flat + [str(dest)])

            # verify no prefix reference survived
            for dep in otool_l(dest):
                if dest.name and self.is_under_prefix(dep):
                    raise RuntimeError(
                        "unrewritten prefix reference in {}: {}".format(dest, dep))
            # copy original file mode 0755; ensure writable already
            self.adhoc_sign(dest)

    def adhoc_sign(self, path):
        run(["codesign", "--force", "--sign", "-", str(path)])

    # ---- python runtime -------------------------------------------------

    def install_python(self):
        if self.pythondir.exists():
            if self.python_archive is None:
                return
            shutil.rmtree(self.pythondir)
        if self.python_archive is None:
            expected = (self.repo / "build" / "macos"
                        / pbs_asset_name(self.python_version))
            raise RuntimeError(
                "Contents/Resources/python missing and no Python archive "
                "for {} (expected {} or pass --python-archive; download "
                "from {})".format(self.python_version, expected,
                                  pbs_asset_url(self.python_version)))
        self.resources.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(self.resources)) as tmp:
            with tarfile.open(self.python_archive, "r:gz") as tf:
                tf.extractall(tmp, filter="tar")
            extracted = Path(tmp) / "python"
            if not extracted.is_dir():
                raise RuntimeError("tarball did not contain a 'python/' dir")
            shutil.move(str(extracted), str(self.pythondir))

    def source_site_dirs(self):
        """Candidate site-packages directories inside the package prefix."""
        ver = self.python_version
        candidates = [
            # Homebrew: HOMEBREW_PREFIX/lib/pythonX.Y/site-packages
            self.prefix / "lib" / ("python" + ver) / "site-packages",
            # Homebrew keg-only python@X.Y
            self.prefix / "opt" / ("python@" + ver) / "lib"
            / ("python" + ver) / "site-packages",
            # MacPorts framework Python
            self.prefix / "Library" / "Frameworks" / "Python.framework"
            / "Versions" / ver / "lib" / ("python" + ver) / "site-packages",
        ]
        return [p for p in candidates if p.is_dir()]

    def locate_package(self, name):
        """Find a Python package in the prefix (or current interpreter)."""
        for site in self.source_site_dirs():
            init = site / name / "__init__.py"
            if init.exists():
                return init.parent
        spec = importlib.util.find_spec(name)
        if spec is not None and spec.origin is not None:
            return Path(spec.origin).parent
        raise RuntimeError(
            "cannot locate python package {!r} in {} or on sys.path".format(
                name, self.prefix))

    def locate_module(self, name):
        """Find an extension module in the prefix (or current interpreter)."""
        for site in self.source_site_dirs():
            for pattern in (name + ".*.so", name + ".so"):
                for so in sorted(site.glob(pattern)):
                    return so
        spec = importlib.util.find_spec(name)
        if spec is not None and spec.origin is not None:
            return Path(spec.origin)
        return None

    def find_tool(self, name, formula=None):
        """Resolve a build/runtime tool under the prefix (or PATH)."""
        candidates = [self.prefix / "bin" / name]
        if formula:
            candidates.append(self.prefix / "opt" / formula / "bin" / name)
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
        for path in candidates:
            if path.exists():
                return path
        return None

    def find_first(self, dirs, name):
        for directory in dirs:
            path = directory / name
            if path.exists():
                return path
        return None

    def collect_python_packages(self):
        def ignore_pycache(directory, names):
            return [n for n in names
                    if n in ("__pycache__",) or n.endswith((".pyc", ".so"))]

        self.sitepackages.mkdir(parents=True, exist_ok=True)

        # pure python + copy non-extension files; .so files are queued
        for pkg in ("gi", "cairo", "dbus"):
            src = self.locate_package(pkg)
            dest = self.sitepackages / pkg
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(src, dest, ignore=ignore_pycache)

        # extension modules: rewrite + place alongside packages
        ext_dests = []
        for pkg in ("gi", "cairo"):
            src = self.locate_package(pkg)
            for so in sorted(src.rglob("*.so")):
                rel = so.relative_to(src)
                dest = self.sitepackages / pkg / rel
                ext_dests.append((so, dest))
                self.add_entry(so, dest, "extension")

        for mod in ("_dbus_bindings", "_dbus_glib_bindings"):
            so = self.locate_module(mod)
            if so is None:
                if mod == "_dbus_bindings":
                    raise RuntimeError("cannot locate {}".format(mod))
                continue
            dest = self.sitepackages / so.name
            ext_dests.append((so, dest))
            self.add_entry(so, dest, "extension")

    def write_sitecustomize(self):
        """Stage the C text-domain shim into bundled site-packages."""
        self.sitepackages.mkdir(parents=True, exist_ok=True)
        (self.sitepackages / "sitecustomize.py").write_text(SITECUSTOMIZE)

    # ---- native seeds ---------------------------------------------------

    def collect_native(self):
        seed_paths = []
        for name in LIB_SEEDS:
            path = self.prefix / "lib" / name
            if not path.exists():
                # Homebrew layouts may only provide versioned names.
                stem = name[:-len(".dylib")] if name.endswith(".dylib") else name
                matches = sorted((self.prefix / "lib").glob(stem + "*.dylib"))
                if len(matches) == 1:
                    path = matches[0]
                elif name == "libgtk-4.1.dylib":
                    candidates = sorted((self.prefix / "lib").glob(
                        "libgtk-4.*.dylib"))
                    if len(candidates) == 1:
                        path = candidates[0]
            if not path.exists():
                self.warnings.append("lib seed missing: {}".format(
                    self.prefix / "lib" / name))
                continue
            seed_paths.append((name, path))
            self.bundle_lib_name(str(path))
        # fallback for a seed referenced via canonical path: ensure the exact
        # symlink path maps to the same name
        for name, path in seed_paths:
            canonical = self.prefix / "lib" / name
            if canonical.exists():
                self.dep_map.setdefault(str(canonical), path.resolve().name)
            self.dep_map.setdefault(str(path), path.resolve().name)

        # GIO dconf settings backend
        gio_mod_dirs = [
            self.prefix / "lib" / "gio" / "modules",
            self.prefix / "opt" / "dconf" / "lib" / "gio" / "modules",
        ]
        gio_mod = self.find_first(gio_mod_dirs, "libdconfsettings.so")
        if gio_mod is None:
            gio_mod = self.find_first(gio_mod_dirs, "libdconfsettings.dylib")
        if gio_mod is not None:
            dest = self.resources / "lib" / "gio" / "modules" / gio_mod.name
            self.add_entry(gio_mod, dest, "module")
            cache_src = gio_mod.parent / "giomodule.cache"
            if cache_src.exists():
                shutil.copyfile(cache_src, dest.parent / "giomodule.cache")
        else:
            self.warnings.append(
                "GIO dconf module missing: libdconfsettings.so or "
                "libdconfsettings.dylib")

        # helper executables
        exe_dirs = [
            self.prefix / "bin",
            self.prefix / "libexec",
            self.prefix / "libexec" / "dconf",
            self.prefix / "opt" / "dconf" / "bin",
            self.prefix / "opt" / "dconf" / "libexec",
        ]
        for exe in ("dbus-daemon", "dbus-send", "dconf-service"):
            src = self.find_first(exe_dirs, exe)
            if src is None:
                self.warnings.append("executable not found: {}".format(exe))
                continue
            # dconf-service lives in libexec in MacPorts; destination is bin
            self.add_entry(src, self.resources / "bin" / exe, "exe")

        # gdk-pixbuf loaders
        loaders_src_dirs = []
        for libdir in (self.prefix / "lib",
                       self.prefix / "opt" / "gdk-pixbuf" / "lib"):
            loaders_src_dirs.append(
                libdir / "gdk-pixbuf-2.0" / "2.10.0" / "loaders")
            loaders_src_dirs.extend(sorted(
                libdir.glob("gdk-pixbuf-*/**/loaders")))
        loaders_src_dirs = list(dict.fromkeys(loaders_src_dirs))
        loaders_dest = self.resources / "lib" / "gdk-pixbuf-2.0" / "loaders"
        for name in PIXBUF_LOADERS:
            src = self.find_first(loaders_src_dirs, name)
            if src is None:
                found = list((self.prefix / "lib").glob(
                    "gdk-pixbuf-*/**/" + name))
                if not found:
                    self.warnings.append("pixbuf loader missing: {}".format(name))
                    continue
                src = found[0]
            self.add_entry(src, loaders_dest / name, "module")

    # ---- resources ------------------------------------------------------

    def stage_hamster(self):
        stage = self.app.parent / (self.app.stem + "-waf-stage")
        if stage.exists():
            shutil.rmtree(stage)
        stage.mkdir(parents=True)

        def ignore(directory, names):
            bad = [n for n in names if n in ("__pycache__", "defs.py")]
            bad += [n for n in names if n.endswith(".pyc")]
            return bad

        for item in ("wscript", "waf", "waflib", "src", "data", "po", "help"):
            src = self.repo / item
            if src.is_dir():
                shutil.copytree(src, stage / item, ignore=ignore)
            elif src.exists():
                shutil.copy2(src, stage / item)

        python_exec = sys.executable
        env = os.environ.copy()
        env["PYTHONDIR"] = str(self.sitepackages)
        env["PATH"] = "{}:{}:{}".format(
            Path(python_exec).parent, self.prefix / "bin", env.get("PATH", ""))
        for args in (
            ["configure", "--prefix", str(self.resources),
             "--skip-gsettings", "--skip-icon-cache-update"],
            ["build"],
            ["install"],
        ):
            res = subprocess.run([python_exec, "waf"] + args, cwd=stage,
                                 env=env, text=True, capture_output=True)
            if res.returncode != 0:
                sys.stderr.write(res.stdout + res.stderr)
                raise RuntimeError("waf {} failed in staging tree".format(args[0]))

        # waf places the subst-generated defs.py in its out dir (stage/build);
        # the install step copies it into the bundled site-packages.
        defs = stage / "build" / "src" / "hamster" / "defs.py"
        if not defs.exists():
            raise RuntimeError("waf staging install did not produce defs.py")
        if not (self.sitepackages / "hamster" / "defs.py").exists():
            raise RuntimeError("waf staging install did not install hamster/defs.py")
        # waf's py feature byte-compiles during install; those .pyc files
        # embed build paths and are not part of the signed bundle contract.
        for cache in list(self.sitepackages.glob("**/__pycache__")):
            shutil.rmtree(cache)
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', defs.read_text())
        self.version = m.group(1) if m else "0.0"

        # Make the installed Python entry scripts relocatable: the bundled
        # interpreter directory is first on PATH in the launcher and in
        # D-Bus activated services, so an env shebang resolves to the bundle
        # (a hard-coded bundle path would still point at the old location
        # once Hamster.app is moved).  D-Bus service files use runtime
        # wrappers that invoke the bundled interpreter explicitly.
        for script in (self.resources / "bin" / "hamster",
                       self.resources / "libexec" / "hamster" / "hamster-service",
                       self.resources / "libexec" / "hamster" / "hamster-windows-service"):
            if not script.exists():
                self.warnings.append("expected installed script missing: {}".format(script))
                continue
            lines = script.read_text().splitlines(keepends=True)
            lines[0] = "#!/usr/bin/env python{}\n".format(self.python_version)
            script.write_text("".join(lines))
            os.chmod(script, 0o755)

        # The .desktop file is not used by the bundle at runtime; strip the
        # build-time absolute Resources path so it is a relocatable template.
        desktop = self.resources / "share" / "applications" / "org.gnome.Hamster.GUI.desktop"
        if desktop.exists():
            desktop.write_text(desktop.read_text().replace(
                str(self.resources), "@RES@"))

    @property
    def python_exec(self):
        return (self.pythondir / "bin" / ("python" + self.python_version))

    def install_typelibs(self):
        """Recompile typelibs with bundle-relative shared-library paths.

        MacPorts/Homebrew typelibs embed absolute paths such as
        /opt/local/lib/libgio-2.0.0.dylib in their shared-library field.
        libgirepository dlopen()s that path to resolve GTypes; with the
        prefix absent (or under hardened runtime, where DYLD_* is stripped)
        type lookup silently resolves to wrong GTypes.  Recompiling from the
        installed .gir files rewrites the field to @loader_path/<lib>, which
        dyld resolves relative to libgirepository in Resources/lib.
        """
        dest = self.resources / "girepository-1.0"
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        src_dirs = [
            self.prefix / "lib" / "girepository-1.0",
            self.prefix / "opt" / "gobject-introspection" / "lib"
            / "girepository-1.0",
        ]
        gir_dirs = [
            self.prefix / "share" / "gir-1.0",
            self.prefix / "opt" / "gobject-introspection" / "share" / "gir-1.0",
        ]
        gir_dirs = [d for d in gir_dirs if d.is_dir()]
        compiler = self.find_tool("g-ir-compiler", "gobject-introspection")
        available = {p.name for p in self.libdir.glob("*.dylib")}
        # Known MacPorts quirk: the GIRepository-2.0 typelib points at the old
        # libgirepository-1.0.1 while PyGObject links the 2.0 library.
        aliases = {"libgirepository-1.0.1.dylib": "libgirepository-2.0.0.dylib"}

        for name in TYPELIBS:
            src = self.find_first(src_dirs, name)
            gir_name = name[:-len(".typelib")] + ".gir"
            gir = self.find_first(gir_dirs, gir_name)
            if src is None:
                self.warnings.append("typelib missing: {}".format(name))
                continue
            if gir is None or compiler is None:
                self.warnings.append(
                    "cannot recompile {} (gir or g-ir-compiler missing); "
                    "copied as-is with absolute shlib path".format(name))
                shutil.copyfile(src, dest / name)
                continue
            m = re.search(r'shared-library="([^"]*)"', gir.read_text(errors="replace"))
            if not m:
                shutil.copyfile(src, dest / name)
                continue
            mapped = []
            for shlib in m.group(1).split(","):
                leaf = Path(shlib).name
                if leaf not in available:
                    real_leaf = (self.prefix / "lib" / leaf).resolve().name
                    if real_leaf in available:
                        leaf = real_leaf
                    elif aliases.get(leaf) in available:
                        leaf = aliases[leaf]
                    else:
                        self.warnings.append(
                            "typelib {} references unbundled library {}".format(
                                name, shlib))
                mapped.append("@loader_path/" + leaf)
            include_args = []
            for directory in gir_dirs:
                include_args += ["--includedir", str(directory)]
            run([str(compiler)] + include_args
                + ["--shared-library", ",".join(mapped),
                   "-o", str(dest / name), str(gir)])

    def compile_schemas(self):
        dest = self.resources / "share" / "glib-2.0" / "schemas"
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        # hamster schema from the source tree
        shutil.copyfile(self.repo / "data" / "org.gnome.hamster.gschema.xml",
                        dest / "org.gnome.hamster.gschema.xml")
        # GTK4's own schemas are needed for GtkSettings widgets/dialogs.
        src_dir = self.prefix / "share" / "glib-2.0" / "schemas"
        for xml in sorted(src_dir.glob("org.gtk.*.xml")):
            shutil.copyfile(xml, dest / xml.name)
        compiler = self.find_tool("glib-compile-schemas", "glib")
        if compiler is None:
            raise RuntimeError("glib-compile-schemas not found in {}".format(
                self.prefix))
        run([str(compiler), "--strict", str(dest)])

    def install_icons(self):
        icons_dest = self.resources / "share" / "icons"
        icons_src = self.prefix / "share" / "icons"
        for theme in ("Adwaita", "hicolor"):
            src = icons_src / theme
            if not src.exists():
                self.warnings.append("icon theme missing: {}".format(src))
                continue
            shutil.copytree(src, icons_dest / theme, dirs_exist_ok=True)
        updater = self.find_tool("gtk4-update-icon-cache", "gtk4")
        if updater is not None:
            for theme in ("Adwaita", "hicolor"):
                d = icons_dest / theme
                if d.exists():
                    subprocess.run([str(updater), "-q", "-f", "-t", str(d)],
                                   check=False)

    def write_pixbuf_cache(self):
        loaders_dest = self.resources / "lib" / "gdk-pixbuf-2.0" / "loaders"
        loaders = sorted(loaders_dest.glob("*.so"))
        if not loaders:
            self.warnings.append("no pixbuf loaders collected")
            return
        query = self.find_tool("gdk-pixbuf-query-loaders", "gdk-pixbuf")
        if query is None:
            self.warnings.append("gdk-pixbuf-query-loaders not found")
            return
        out = run([str(query)] + [str(p) for p in loaders]).stdout
        # Ship a template: the launcher renders the cache into
        # $XDG_RUNTIME_DIR with the actual bundle location each start, so
        # no build-time absolute path matters once the app is moved.
        prefix = str(self.resources)
        template = out.replace(prefix, "@RES@")
        if prefix in template:
            raise RuntimeError("loaders.cache template still contains bundle path")
        cache_dir = self.resources / "lib" / "gdk-pixbuf-2.0"
        (cache_dir / "loaders.cache.in").write_text(template)
        (cache_dir / "loaders.cache").unlink(missing_ok=True)

    def install_dbus_files(self):
        # Session-bus configuration and service files are shipped as
        # templates (placeholders @RUNTIME@).  The launcher renders them
        # into $XDG_RUNTIME_DIR at every start, with Exec= pointing at
        # runtime wrappers that invoke the bundled interpreter explicitly.
        # That keeps the signed bundle immutable and relocatable: no
        # build-time absolute path is used by dbus-daemon.
        services = self.resources / "share" / "dbus-1" / "services"
        if services.exists():
            for stale in services.iterdir():
                if stale.is_file():
                    stale.unlink()
        services.mkdir(parents=True, exist_ok=True)
        # service file base name -> (D-Bus name, wrapper in $RUNTIME/bin)
        service_templates = {
            "org.gnome.Hamster": ("org.gnome.Hamster", "hamster-service"),
            "org.gnome.Hamster.GUI": ("org.gnome.Hamster.GUI", "hamster-gui-service"),
            "org.gnome.Hamster.WindowServer": (
                "org.gnome.Hamster.WindowServer", "hamster-windows-service"),
            "ca.desrt.dconf": ("ca.desrt.dconf", "dconf-service"),
        }
        for filename, (name, wrapper) in service_templates.items():
            (services / (filename + ".service.in")).write_text(
                "[D-BUS Service]\n"
                "Name={name}\n"
                "Exec=\"@RUNTIME@/bin/{wrapper}\"\n".format(
                    name=name, wrapper=wrapper))

        etc_dbus = self.resources / "etc" / "dbus-1"
        etc_dbus.mkdir(parents=True, exist_ok=True)
        (etc_dbus / "session.conf").unlink(missing_ok=True)
        (etc_dbus / "session.conf.in").write_text(
            '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"\n'
            ' "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
            "<busconfig>\n"
            "  <type>session</type>\n"
            "  <keep_umask/>\n"
            "  <auth>EXTERNAL</auth>\n"
            "  <!-- fixed socket at $XDG_RUNTIME_DIR/bus (plain unix, no launchd) -->\n"
            "  <listen>unix:runtime=yes</listen>\n"
            "  <servicedir>@RUNTIME@/dbus-1/services</servicedir>\n"
            "  <policy context=\"default\">\n"
            "    <allow send_destination=\"*\" eavesdrop=\"true\"/>\n"
            "    <allow eavesdrop=\"true\"/>\n"
            "    <allow own=\"*\"/>\n"
            "  </policy>\n"
            "</busconfig>\n")

    def verify_locale_and_data(self):
        locale = self.resources / "share" / "locale"
        if not locale.exists() or not any(locale.rglob("hamster.mo")):
            # fall back to built .mo files
            built = self.repo / "build" / "po"
            if built.exists():
                locale.mkdir(parents=True, exist_ok=True)
                for mo in built.glob("*.mo"):
                    lang = mo.stem
                    d = locale / lang / "LC_MESSAGES"
                    d.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(mo, d / "hamster.mo")
            else:
                self.warnings.append("no locale .mo files installed")
        data_dir = self.resources / "share" / "hamster"
        if not (data_dir / "hamster.db").exists():
            self.warnings.append("share/hamster/hamster.db missing after waf install")

    def install_gtk_locale(self):
        """Copy GTK's own (gtk40) catalogs for stock widget strings.

        hamster's .mo files do not cover GTK's built-in strings (file chooser
        buttons etc.), which live in the gtk40 domain.  GTK binds that domain
        to its compile-time locale dir at Gtk.init; i18n.setup_gtk_locale()
        rebinds it to the bundle's locale dir at startup.
        """
        src_root = self.prefix / "share" / "locale"
        dest_root = self.resources / "share" / "locale"
        count = 0
        total = 0
        for mo in sorted(src_root.glob("*/LC_MESSAGES/gtk40.mo")):
            lang = mo.parent.parent.name
            dest = dest_root / lang / "LC_MESSAGES" / "gtk40.mo"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(mo, dest)
            count += 1
            total += mo.stat().st_size
        print("gtk40 locale catalogs: {} files, {:.2f} MB".format(
            count, total / 1e6))
        if count == 0:
            self.warnings.append(
                "gtk40.mo locale catalogs not found in {}".format(src_root))

    def install_lproj(self):
        """Declare bundle localizations so AppKit localizes native panels.

        The export save dialog is a native NSSavePanel (GtkFileDialog on
        Quartz).  AppKit picks the panel label language from the app
        bundle's supported localizations, which it derives from
        Resources/<lang>.lproj directories; without them the panels stay
        English even under a German locale.  A minimal InfoPlist.strings
        per language in po/LINGUAS is enough -- the panel strings
        themselves come from AppKit's own catalogs.
        """
        linguas = self.repo / "po" / "LINGUAS"
        if not linguas.exists():
            self.warnings.append("po/LINGUAS missing; no .lproj generated")
            return
        langs = []
        for line in linguas.read_text().splitlines():
            lang = line.split("#", 1)[0].strip()
            if not lang:
                continue
            # lproj names carry no gettext modifier: ca@valencia -> ca
            lang = lang.split("@", 1)[0]
            if lang not in langs:
                langs.append(lang)
        for lang in langs:
            lproj = self.resources / (lang + ".lproj")
            lproj.mkdir(parents=True, exist_ok=True)
            (lproj / "InfoPlist.strings").write_text(
                'CFBundleName = "Hamster";\n'
                'CFBundleDisplayName = "Hamster";\n',
                encoding="utf-8")
        print("lproj localizations: {}".format(", ".join(langs)))

    def write_icon(self):
        """Build Resources/Hamster.icns from the scalable app icon."""
        svg = self.repo / "data" / "art" / "scalable" / "org.gnome.Hamster.GUI.svg"
        rsvg = self.find_tool("rsvg-convert", "librsvg")
        iconutil = shutil.which("iconutil") or "/usr/bin/iconutil"
        if not svg.exists() or rsvg is None or not Path(iconutil).exists():
            self.warnings.append(
                "cannot build Hamster.icns (icon svg, rsvg-convert or iconutil missing)")
            return
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "Hamster.iconset"
            iconset.mkdir()
            for size in (16, 32, 128, 256, 512):
                for scale, suffix in ((1, ""), (2, "@2x")):
                    px = size * scale
                    out = iconset / "icon_{}x{}{}.png".format(size, size, suffix)
                    res = subprocess.run(
                        [str(rsvg), "-w", str(px), "-h", str(px), "-o", str(out), str(svg)],
                        capture_output=True, text=True)
                    if res.returncode != 0:
                        self.warnings.append("rsvg-convert failed for {}px: {}".format(
                            px, res.stderr.strip()))
                        return
            dest = self.resources / "Hamster.icns"
            res = subprocess.run(
                [str(iconutil), "-c", "icns", "-o", str(dest), str(iconset)],
                capture_output=True, text=True)
            if res.returncode != 0:
                self.warnings.append("iconutil failed: {}".format(res.stderr.strip()))

    def write_plist_and_launcher(self):
        (self.contents / "Info.plist").write_text(
            INFO_PLIST.format(version=getattr(self, "version", "0.0")))
        launcher = self.contents / "MacOS" / "Hamster"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text(LAUNCHER.replace(
            "python3.12", "python" + self.python_version))
        os.chmod(launcher, 0o755)

        # GUI interpreter symlink in Contents/MacOS.  NSBundle resolves the
        # main bundle to Hamster.app only when the running executable lives in
        # Contents/MacOS; AppKit then reads CFBundleName (application-menu
        # title) and the Resources/<lang>.lproj localizations (native Window
        # menu and standard panels such as NSSavePanel).  The target is
        # relative so the bundle stays relocatable; it is the same,
        # already-signed interpreter, so no extra code signing is needed.
        gui_python = self.contents / "MacOS" / ("python" + self.python_version)
        gui_python.unlink(missing_ok=True)
        gui_python.symlink_to(
            Path("..") / "Resources" / "python" / "bin"
            / ("python" + self.python_version))

    # ---- pruning --------------------------------------------------------

    def bundle_size(self):
        total = 0
        for path in self.contents.rglob("*"):
            try:
                if path.is_file() and not path.is_symlink():
                    total += path.stat().st_size
            except OSError:
                pass
        return total

    def prune(self):
        """Remove provably unused parts of the bundled CPython runtime.

        Only Tk/Tcl/tkinter/idlelib/turtledemo and pip/ensurepip/setuptools
        are candidates; linked libraries (X11/xcb, ICU, ...) are never
        touched.  If any kept Mach-O still references a Tcl/Tk library the
        whole Tk/Tcl group is kept.
        """
        before = self.bundle_size()
        py = self.pythondir
        py_lib = "lib/python{}".format(self.python_version)
        sitepkg = py_lib + "/site-packages"
        tkinter_ext = "_tkinter.cpython-{}-darwin.so".format(self.python_abi)
        candidates = []
        for rel in (
            py_lib + "/tkinter",
            py_lib + "/idlelib",
            py_lib + "/turtledemo",
            py_lib + "/ensurepip",
            "lib/itcl4.3.9",
            "lib/tcl9",
            "lib/tcl9.0",
            "lib/tk9.0",
            sitepkg + "/pip",
            sitepkg + "/setuptools",
            sitepkg + "/pkg_resources",
            sitepkg + "/_distutils_hack",
            sitepkg + "/distutils-precedence.pth",
            py_lib + "/lib-dynload/" + tkinter_ext,
        ):
            p = py / rel
            if p.exists() or p.is_symlink():
                candidates.append(p)
        for pattern in (
            "lib/libtcl*.dylib",
            "lib/libtk*.dylib",
            "lib/itcl*",
            "lib/tcl[0-9]*",
            "lib/tk[0-9]*",
            sitepkg + "/pip-*.dist-info",
            sitepkg + "/setuptools-*.dist-info",
            "bin/pip", "bin/pip3", "bin/pip" + self.python_version,
            "bin/idle3", "bin/idle" + self.python_version,
        ):
            for p in py.glob(pattern):
                if p not in candidates:
                    candidates.append(p)

        target_set = {p.resolve() for p in candidates}
        removing_libs = {
            p.name for p in candidates
            if p.suffix in (".dylib", ".so")
            and p.name.startswith(("libtcl", "libtk"))
        }
        referenced = set()
        if removing_libs:
            for path in sorted(self.contents.rglob("*")):
                if not path.is_file() or path.is_symlink():
                    continue
                try:
                    if not is_macho(path):
                        continue
                except Exception:
                    continue
                if path.resolve() in target_set:
                    continue
                for dep in otool_l(path):
                    if Path(dep).name in removing_libs:
                        referenced.add(Path(dep).name)
        if referenced:
            self.warnings.append(
                "prune: keeping Tk/Tcl (still referenced by kept Mach-O: {})".format(
                    ", ".join(sorted(referenced))))
            candidates = [
                p for p in candidates
                if not (p.name in referenced or p.name.startswith(("libtcl", "libtk"))
                        or p.name == tkinter_ext)
            ]

        removed_bytes = 0
        for p in candidates:
            try:
                if p.is_dir() and not p.is_symlink():
                    size = sum(f.stat().st_size for f in p.rglob("*")
                               if f.is_file() and not f.is_symlink())
                    shutil.rmtree(p)
                else:
                    size = p.lstat().st_size if p.exists() or p.is_symlink() else 0
                    p.unlink()
            except FileNotFoundError:
                continue
            removed_bytes += size
        after = self.bundle_size()
        print("prune: removed {} files/dirs, {:.1f} MB; bundle {:.1f} MB -> {:.1f} MB".format(
            len(candidates), removed_bytes / 1e6, before / 1e6, after / 1e6))

    # ---- driver ---------------------------------------------------------

    def run_all(self):
        self.install_python()
        self.stage_hamster()           # creates Resources tree + python package
        self.collect_python_packages()  # gi/cairo/dbus pure python + .so seeds
        self.write_sitecustomize()      # C text domain for GtkBuilder .ui strings
        self.collect_native()           # dylib seeds, loaders, exes, gio module
        self.rewrite_all()              # install_name_tool + ad-hoc signing
        self.install_typelibs()
        self.compile_schemas()
        self.install_icons()
        self.write_pixbuf_cache()
        self.install_dbus_files()
        self.verify_locale_and_data()
        self.install_gtk_locale()
        self.install_lproj()
        self.write_icon()
        self.write_plist_and_launcher()
        if self.prune_enabled:
            self.prune()
        if self.sign:
            self.sign_bundle()
        self.audit()

    def sign_bundle(self):
        # individual Mach-Os were signed as they were rewritten; sign the
        # outer bundle last.
        run(["codesign", "--force", "--sign", "-",
             "--identifier", "org.gnome.Hamster", str(self.app)])

    def audit(self):
        bad = []
        count = 0
        archs = set()
        macho_paths = set()
        for path in sorted(self.contents.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if not is_macho(path):
                continue
            count += 1
            macho_paths.add(path)
            archs.update(run(["lipo", "-archs", str(path)]).stdout.split())
            for dep in otool_l(path):
                if (dep.startswith(self.prefix_str + "/")
                        or dep.startswith(str(self.prefix) + "/")
                        or "/Cellar/" in dep):
                    bad.append((path, dep))
        print("audit: {} Mach-O files, {} prefix references, archs={}".format(
            count, len(bad), ",".join(sorted(archs))))
        for path, dep in bad:
            print("  BAD {} -> {}".format(path, dep))
        # Typelibs are not Mach-O but also carry shared-library paths.
        typelib_bad = []
        for path in sorted((self.resources / "girepository-1.0").glob("*.typelib")):
            if self.prefix_str.encode() in path.read_bytes():
                typelib_bad.append(path)
        print("audit: {} typelib files, {} prefix references".format(
            len(list((self.resources / "girepository-1.0").glob("*.typelib"))),
            len(typelib_bad)))
        for path in typelib_bad:
            print("  BAD typelib {}".format(path))
        # Relocatability audit: no non-Mach-O file may embed the build-time
        # bundle path.  defs.py is the only allowed exception: its
        # DATA_DIR fallback is overridden at runtime by HAMSTER_DATA_DIR.
        allowed = {self.sitepackages / "hamster" / "defs.py"}
        prefix_bytes = str(self.resources).encode()
        baked = []
        for path in sorted(self.contents.rglob("*")):
            if (not path.is_file() or path.is_symlink() or path in allowed
                    or path in macho_paths):
                continue
            try:
                if prefix_bytes in path.read_bytes():
                    baked.append(path)
            except OSError:
                continue
        print("audit: {} files with baked bundle path (excluding defs.py fallback)".format(
            len(baked)))
        for path in baked:
            print("  BAD baked path {}".format(path))
        problems = len(bad) + len(typelib_bad) + len(baked)
        if archs - {"arm64"}:
            print("  BAD architectures: {}".format(",".join(sorted(archs))))
            problems += 1
        if problems:
            raise RuntimeError("audit found {} problem(s)".format(problems))
        for w in self.warnings:
            print("warning: " + w)


def main():
    ensure_venv_reexec()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prefix", default="/opt/local",
                        help="package manager prefix (default: /opt/local)")
    parser.add_argument("--app", default=str(REPO_ROOT / "build/macos/Hamster.app"),
                        help="destination .app bundle")
    parser.add_argument("--python-archive", default=None,
                        help="python-build-standalone install_only.tar.gz "
                             "(default: build/macos/<asset for --python-version>)")
    parser.add_argument("--python-version", default="3.12",
                        type=python_version_arg,
                        help="bundle Python major.minor (default: 3.12; "
                             "supported: 3.12, 3.14) must match the prefix's "
                             "gi/cairo extensions")
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument("--no-prune", action="store_true",
                        help="skip conservative pruning of Tk/Tcl and pip")
    parser.add_argument("--no-sign", action="store_true",
                        help="skip ad-hoc codesign (files will not run on arm64)")
    args = parser.parse_args()

    Collector(args.prefix, args.app, args.python_archive, args.repo,
              sign=not args.no_sign, prune=not args.no_prune,
              python_version=args.python_version).run_all()


if __name__ == "__main__":
    main()
