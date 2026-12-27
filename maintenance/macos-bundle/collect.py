#!/usr/bin/env python3
"""Collect runtime dependencies for a self-contained Hamster.app (macOS).

Spike implementation for milestone M0 of docs/macos-dmg-release.md.  Given a
package-manager prefix (MacPorts ``/opt/local`` locally, Homebrew in CI) and an
application bundle path, this script:

  * extracts a relocatable CPython (python-build-standalone) into
    ``Contents/Resources/python``;
  * walks ``otool -L`` recursively from the GTK4/GLib/Pango/Cairo/D-Bus/dconf
    closure, the Python extension modules (``gi``, ``cairo``, ``dbus``) and
    the helper executables, copies everything into ``Contents/Resources/lib``
    and rewrites install names/ids to bundle-relative ``@loader_path/...``
    paths;
  * copies the pure-Python parts of ``gi``, ``cairo`` and ``dbus`` into the
    bundled Python's site-packages;
  * stages the hamster package with a waf install into ``Contents/Resources``
    (``DATA_DIR`` is baked to the absolute bundle Resources path for now;
    the HAMSTER_DATA_DIR override is M1 work);
  * copies typelibs, compiled GSettings schemas, icon themes, pixbuf loaders
    (and regenerates loaders.cache), the GIO dconf module, D-Bus service
    files and a private-bus session.conf;
  * writes Info.plist and a shell launcher that sets the environment, manages
    the private session bus and starts the GUI.

Signing is done separately by ``sign.py``; this script applies a plain ad-hoc
signature to every Mach-O it rewrites because arm64 dyld requires one, and
signs the outer bundle.

Usage (run with the project venv interpreter, which can import gi/cairo/dbus):

    .venv/bin/python maintenance/macos-bundle/collect.py \
        --prefix /opt/local \
        --app build/macos/spikes/Hamster.app \
        --python-archive build/macos/cpython-3.12.16+20261215-aarch64-apple-darwin-install_only.tar.gz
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

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key><string>en</string>
    <key>CFBundleDisplayName</key><string>Hamster</string>
    <key>CFBundleExecutable</key><string>Hamster</string>
    <key>CFBundleIdentifier</key><string>org.gnome.Hamster</string>
    <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
    <key>CFBundleName</key><string>Hamster</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>{version}</string>
    <key>CFBundleVersion</key><string>{version}</string>
    <key>LSMinimumSystemVersion</key><string>27.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSPrincipalClass</key><string>NSApplication</string>
</dict>
</plist>
"""

LAUNCHER = r"""#!/bin/sh
# Hamster.app launcher (M0 spike): sets the bundle environment, starts or
# reuses the private D-Bus session bus and runs the bundled hamster CLI.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
CONTENTS=$(cd "$HERE/.." && pwd)
RES="$CONTENTS/Resources"

export GI_TYPELIB_PATH="$RES/girepository-1.0"
export GIO_MODULE_DIR="$RES/lib/gio/modules"
export GDK_PIXBUF_MODULE_FILE="$RES/lib/gdk-pixbuf-2.0/loaders.cache"
export GSETTINGS_SCHEMA_DIR="$RES/share/glib-2.0/schemas"
export XDG_DATA_DIRS="$RES/share"
export GTK_EXE_PREFIX="$RES"
export GTK_DATA_PREFIX="$RES"
export XDG_RUNTIME_DIR="$HOME/Library/Caches/org.gnome.Hamster/run"
export PATH="$RES/bin:$RES/python/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PYTHONNOUSERSITE=1
# Never let Python write __pycache__ inside the signed bundle: new files
# invalidate the code signature ("a sealed resource is missing or invalid").
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH PYTHONHOME

mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

BUS_SOCKET="$XDG_RUNTIME_DIR/bus"
BUS_PIDFILE="$XDG_RUNTIME_DIR/bus.pid"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$BUS_SOCKET"

bus_alive() {
    "$RES/bin/dbus-send" --session --print-reply --reply-timeout=1000 \
        --dest=org.freedesktop.DBus /org/freedesktop/DBus \
        org.freedesktop.DBus.ListNames >/dev/null 2>&1
}

STARTED_BUS=0
BUS_PID=""

if bus_alive; then
    DBUS_LOG="$XDG_RUNTIME_DIR/launcher.log"
    echo "hamster-launcher: reusing live private bus at $DBUS_SESSION_BUS_ADDRESS" >>"$DBUS_LOG"
else
    # Stale socket or no bus: clean up and start a new private bus.
    rm -f "$BUS_SOCKET" "$BUS_PIDFILE"
    if ! "$RES/bin/dbus-daemon" --config-file="$RES/etc/dbus-1/session.conf" \
            --fork --print-pid \
            >"$BUS_PIDFILE" 2>"$XDG_RUNTIME_DIR/launcher.log"; then
        echo "hamster-launcher: failed to start private dbus-daemon" >&2
        cat "$XDG_RUNTIME_DIR/launcher.log" >&2
        exit 1
    fi
    BUS_PID=$(head -n 1 "$BUS_PIDFILE" | tr -dc '0-9')
    STARTED_BUS=1
    echo "hamster-launcher: started private bus pid=$BUS_PID at $DBUS_SESSION_BUS_ADDRESS" \
        >>"$XDG_RUNTIME_DIR/launcher.log"
fi

cleanup() {
    rc=$?
    if [ "$STARTED_BUS" = 1 ] && [ -n "$BUS_PID" ]; then
        kill "$BUS_PID" 2>/dev/null || true
        i=0
        while kill -0 "$BUS_PID" 2>/dev/null && [ "$i" -lt 50 ]; do
            sleep 0.1
            i=$((i + 1))
        done
        kill -9 "$BUS_PID" 2>/dev/null || true
        rm -f "$BUS_SOCKET" "$BUS_PIDFILE"
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [ "$#" -eq 0 ]; then
    set -- overview
fi

"$RES/python/bin/python3.12" "$RES/bin/hamster" "$@"
"""


def run(cmd, **kwargs):
    """Run a command, printing it on failure."""
    try:
        return subprocess.run(cmd, check=True, text=True,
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
    venv_py = REPO_ROOT / ".venv" / "bin" / "python3.12"
    if venv_py.exists() and Path(sys.executable).resolve() != venv_py.resolve():
        os.execv(str(venv_py), [str(venv_py), __file__] + sys.argv[1:])


class Collector:
    def __init__(self, prefix, app, python_archive, repo, sign=True):
        self.prefix = Path(prefix).resolve()
        self.prefix_str = str(Path(prefix))
        self.app = Path(app).resolve()
        self.contents = self.app / "Contents"
        self.resources = self.contents / "Resources"
        self.libdir = self.resources / "lib"
        self.pythondir = self.resources / "python"
        self.sitepackages = (self.pythondir / "lib" / "python3.12"
                             / "site-packages")
        self.python_archive = Path(python_archive).resolve() if python_archive else None
        self.repo = Path(repo).resolve()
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
            raise RuntimeError("Contents/Resources/python missing and no "
                               "--python-archive given")
        self.resources.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(self.resources)) as tmp:
            with tarfile.open(self.python_archive, "r:gz") as tf:
                tf.extractall(tmp, filter="tar")
            extracted = Path(tmp) / "python"
            if not extracted.is_dir():
                raise RuntimeError("tarball did not contain a 'python/' dir")
            shutil.move(str(extracted), str(self.pythondir))

    def collect_python_packages(self):
        def package_dir(name):
            spec = importlib.util.find_spec(name)
            if spec is None or spec.origin is None:
                raise RuntimeError("cannot locate python package {!r}".format(name))
            return Path(spec.origin).parent

        def ignore_pycache(directory, names):
            return [n for n in names if n in ("__pycache__",) or n.endswith(".pyc")]

        self.sitepackages.mkdir(parents=True, exist_ok=True)

        # pure python + copy non-extension files; .so files are queued
        for pkg in ("gi", "cairo", "dbus"):
            src = package_dir(pkg)
            dest = self.sitepackages / pkg
            if dest.exists():
                shutil.rmtree(dest)
            def ignore(pkg_src):
                def _ignore(directory, names):
                    ignored = ignore_pycache(directory, names)
                    for n in names:
                        if n.endswith(".so"):
                            ignored.append(n)
                    return ignored
                return _ignore
            shutil.copytree(src, dest, ignore=ignore(src))

        # extension modules: rewrite + place alongside packages
        ext_dests = []
        for pkg in ("gi", "cairo"):
            src = package_dir(pkg)
            for so in sorted(src.rglob("*.so")):
                rel = so.relative_to(src)
                dest = self.sitepackages / pkg / rel
                ext_dests.append((so, dest))
                self.add_entry(so, dest, "extension")

        for mod in ("_dbus_bindings", "_dbus_glib_bindings"):
            spec = importlib.util.find_spec(mod)
            if spec is None or spec.origin is None:
                if mod == "_dbus_bindings":
                    raise RuntimeError("cannot locate {}".format(mod))
                continue
            so = Path(spec.origin)
            dest = self.sitepackages / so.name
            ext_dests.append((so, dest))
            self.add_entry(so, dest, "extension")

    def write_sitecustomize(self):
        """Shim locale.bindtextdomain/textdomain for python-build-standalone.

        python-build-standalone CPython is built without gettext in _locale,
        so locale.bindtextdomain/textdomain (present in MacPorts' CPython)
        do not exist.  hamster/lib/i18n.py calls them unconditionally.
        M1 should make i18n.py tolerate their absence; for the M0 spike this
        bundle-local shim avoids touching tracked sources.
        """
        (self.sitepackages / "sitecustomize.py").write_text(
            '"""Hamster.app M0 shim: alias missing locale gettext helpers."""\n'
            "import gettext\n"
            "import locale\n"
            "if not hasattr(locale, 'bindtextdomain'):\n"
            "    locale.bindtextdomain = gettext.bindtextdomain\n"
            "if not hasattr(locale, 'textdomain'):\n"
            "    locale.textdomain = gettext.textdomain\n"
        )

    # ---- native seeds ---------------------------------------------------

    def collect_native(self):
        for name in LIB_SEEDS:
            path = self.prefix / "lib" / name
            if not path.exists():
                self.warnings.append("lib seed missing: {}".format(path))
                continue
            self.bundle_lib_name(str(path))
        # fallback for a seed referenced via canonical path: ensure the exact
        # symlink path maps to the same name
        for name in LIB_SEEDS:
            path = self.prefix / "lib" / name
            if path.exists():
                self.dep_map.setdefault(str(path), path.resolve().name)

        # GIO dconf settings backend
        gio_mod = self.prefix / "lib" / "gio" / "modules" / "libdconfsettings.so"
        if gio_mod.exists():
            dest = self.resources / "lib" / "gio" / "modules" / "libdconfsettings.so"
            self.add_entry(gio_mod, dest, "module")
            cache_src = gio_mod.parent / "giomodule.cache"
            if cache_src.exists():
                shutil.copyfile(cache_src, dest.parent / "giomodule.cache")

        # helper executables
        for exe in ("dbus-daemon", "dbus-send", "dconf-service"):
            candidates = [self.prefix / "bin" / exe,
                          self.prefix / "libexec" / exe]
            src = next((p for p in candidates if p.exists()), None)
            if src is None:
                self.warnings.append("executable not found: {}".format(exe))
                continue
            # dconf-service lives in libexec in MacPorts; destination is bin
            self.add_entry(src, self.resources / "bin" / exe, "exe")

        # gdk-pixbuf loaders
        loaders_src = self.prefix / "lib" / "gdk-pixbuf-2.0" / "2.10.0" / "loaders"
        loaders_dest = self.resources / "lib" / "gdk-pixbuf-2.0" / "loaders"
        for name in PIXBUF_LOADERS:
            src = loaders_src / name
            if not src.exists():
                # Homebrew layouts may differ; search for the loader
                found = list((self.prefix / "lib").glob(
                    "gdk-pixbuf-2.0/**/" + name))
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
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', defs.read_text())
        self.version = m.group(1) if m else "0.0"

        # Point installed Python entry scripts at the bundled interpreter so
        # D-Bus activation does not depend on PATH.  (Relocatable wrappers are
        # M1 work; absolute shebangs are fine for this fixed-path spike.)
        for script in (self.resources / "bin" / "hamster",
                       self.resources / "libexec" / "hamster" / "hamster-service",
                       self.resources / "libexec" / "hamster" / "hamster-windows-service"):
            if not script.exists():
                self.warnings.append("expected installed script missing: {}".format(script))
                continue
            lines = script.read_text().splitlines(keepends=True)
            lines[0] = "#!{}/python/bin/python3.12\n".format(self.resources)
            script.write_text("".join(lines))
            os.chmod(script, 0o755)

    @property
    def python_exec(self):
        return self.pythondir / "bin" / "python3.12"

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
        src_dir = self.prefix / "lib" / "girepository-1.0"
        gir_dir = self.prefix / "share" / "gir-1.0"
        compiler = self.prefix / "bin" / "g-ir-compiler"
        available = {p.name for p in self.libdir.glob("*.dylib")}
        # Known MacPorts quirk: the GIRepository-2.0 typelib points at the old
        # libgirepository-1.0.1 while PyGObject links the 2.0 library.
        aliases = {"libgirepository-1.0.1.dylib": "libgirepository-2.0.0.dylib"}

        for name in TYPELIBS:
            src = src_dir / name
            gir = gir_dir / (name[:-len(".typelib")] + ".gir")
            if not src.exists():
                self.warnings.append("typelib missing: {}".format(name))
                continue
            if not gir.exists() or not compiler.exists():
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
            run([str(compiler), "--includedir", str(gir_dir),
                 "--shared-library", ",".join(mapped),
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
        compiler = self.prefix / "bin" / "glib-compile-schemas"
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
        updater = self.prefix / "bin" / "gtk4-update-icon-cache"
        if updater.exists():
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
        out = run([str(self.prefix / "bin" / "gdk-pixbuf-query-loaders")]
                  + [str(p) for p in loaders]).stdout
        cache = self.resources / "lib" / "gdk-pixbuf-2.0" / "loaders.cache"
        cache.write_text(out)

    def install_dbus_files(self):
        # dconf service file (waf install provides the Hamster ones)
        services = self.resources / "share" / "dbus-1" / "services"
        services.mkdir(parents=True, exist_ok=True)
        dconf_service = self.prefix / "share" / "dbus-1" / "services" / "ca.desrt.dconf.service"
        if dconf_service.exists():
            text = dconf_service.read_text()
            text = re.sub(r"(?m)^Exec=.*$",
                          "Exec={}/bin/dconf-service".format(self.resources),
                          text)
            (services / "ca.desrt.dconf.service").write_text(text)
        else:
            (services / "ca.desrt.dconf.service").write_text(
                "[D-BUS Service]\nName=ca.desrt.dconf\n"
                "Exec={}/bin/dconf-service\n".format(self.resources))

        # verify hamster service files exist and reference the bundle
        expected = {
            "org.gnome.Hamster.service":
                "{}/libexec/hamster/hamster-service".format(self.resources),
            "org.gnome.Hamster.WindowServer.service":
                "{}/libexec/hamster/hamster-windows-service".format(self.resources),
            "org.gnome.Hamster.GUI.service":
                "{}/bin/hamster --gapplication-service".format(self.resources),
        }
        for name, exec_path in expected.items():
            path = services / name
            if not path.exists():
                path.write_text("[D-BUS Service]\nName={}\nExec={}\n".format(
                    name[:-len(".service")], exec_path))
            else:
                text = path.read_text()
                if exec_path not in text:
                    self.warnings.append(
                        "service file {} Exec differs from expected: {}".format(
                            name, text.strip()))

        etc_dbus = self.resources / "etc" / "dbus-1"
        etc_dbus.mkdir(parents=True, exist_ok=True)
        (etc_dbus / "session.conf").write_text(
            '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"\n'
            ' "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
            "<busconfig>\n"
            "  <type>session</type>\n"
            "  <keep_umask/>\n"
            "  <auth>EXTERNAL</auth>\n"
            "  <!-- fixed socket at $XDG_RUNTIME_DIR/bus (plain unix, no launchd) -->\n"
            "  <listen>unix:runtime=yes</listen>\n"
            "  <servicedir>{res}/share/dbus-1/services</servicedir>\n"
            "  <policy context=\"default\">\n"
            "    <allow send_destination=\"*\" eavesdrop=\"true\"/>\n"
            "    <allow eavesdrop=\"true\"/>\n"
            "    <allow own=\"*\"/>\n"
            "  </policy>\n"
            "</busconfig>\n".format(res=self.resources))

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

    def write_plist_and_launcher(self):
        (self.contents / "Info.plist").write_text(
            INFO_PLIST.format(version=getattr(self, "version", "0.0")))
        launcher = self.contents / "MacOS" / "Hamster"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text(LAUNCHER)
        os.chmod(launcher, 0o755)

    # ---- driver ---------------------------------------------------------

    def run_all(self):
        self.install_python()
        self.stage_hamster()           # creates Resources tree + python package
        self.collect_python_packages()  # gi/cairo/dbus pure python + .so seeds
        self.write_sitecustomize()
        self.collect_native()           # dylib seeds, loaders, exes, gio module
        self.rewrite_all()              # install_name_tool + ad-hoc signing
        self.install_typelibs()
        self.compile_schemas()
        self.install_icons()
        self.write_pixbuf_cache()
        self.install_dbus_files()
        self.verify_locale_and_data()
        self.write_plist_and_launcher()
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
        for path in sorted(self.contents.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if not is_macho(path):
                continue
            count += 1
            for dep in otool_l(path):
                if (dep.startswith(self.prefix_str + "/")
                        or dep.startswith(str(self.prefix) + "/")
                        or "/Cellar/" in dep):
                    bad.append((path, dep))
        print("audit: {} Mach-O files, {} prefix references".format(count, len(bad)))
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
        if bad or typelib_bad:
            raise RuntimeError("audit found {} external references".format(
                len(bad) + len(typelib_bad)))
        for w in self.warnings:
            print("warning: " + w)


def main():
    ensure_venv_reexec()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prefix", default="/opt/local",
                        help="package manager prefix (default: /opt/local)")
    parser.add_argument("--app", default=str(REPO_ROOT / "build/macos/spikes/Hamster.app"),
                        help="destination .app bundle")
    parser.add_argument("--python-archive", default=None,
                        help="python-build-standalone install_only.tar.gz")
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument("--no-sign", action="store_true",
                        help="skip ad-hoc codesign (files will not run on arm64)")
    args = parser.parse_args()

    Collector(args.prefix, args.app, args.python_archive, args.repo,
              sign=not args.no_sign).run_all()


if __name__ == "__main__":
    main()
