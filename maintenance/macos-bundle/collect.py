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
        --app build/macos/Hamster.app \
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

HERE=$(cd "$(dirname "$0")" && pwd)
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

PYTHON_Q=$(quote_sq "$RES/python/bin/python3.12")
write_wrapper "$RUNTIME/bin/hamster" "$PYTHON_Q" "$(quote_sq "$RES/bin/hamster")"
write_wrapper "$RUNTIME/bin/hamster-service" "$PYTHON_Q" \
    "$(quote_sq "$RES/libexec/hamster/hamster-service")"
write_wrapper "$RUNTIME/bin/hamster-windows-service" "$PYTHON_Q" \
    "$(quote_sq "$RES/libexec/hamster/hamster-windows-service")"
write_wrapper "$RUNTIME/bin/hamster-gui-service" "$PYTHON_Q" \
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

STARTED_BUS=0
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
    STARTED_BUS=1
    echo "hamster-launcher: started private bus pid=$BUS_PID at $DBUS_SESSION_BUS_ADDRESS" \
        >>"$RUNTIME/launcher.log"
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
    def __init__(self, prefix, app, python_archive, repo, sign=True, prune=True):
        self.prefix = Path(prefix).resolve()
        self.prefix_str = str(Path(prefix))
        self.app = Path(app).resolve()
        self.prune_enabled = prune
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
            lines[0] = "#!/usr/bin/env python3.12\n"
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

    def write_icon(self):
        """Build Resources/Hamster.icns from the scalable app icon."""
        svg = self.repo / "data" / "art" / "scalable" / "org.gnome.Hamster.GUI.svg"
        rsvg = shutil.which("rsvg-convert") or str(self.prefix / "bin" / "rsvg-convert")
        iconutil = shutil.which("iconutil") or "/usr/bin/iconutil"
        if not svg.exists() or not Path(rsvg).exists() or not Path(iconutil).exists():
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
        launcher.write_text(LAUNCHER)
        os.chmod(launcher, 0o755)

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
        candidates = []
        for rel in (
            "lib/python3.12/tkinter",
            "lib/python3.12/idlelib",
            "lib/python3.12/turtledemo",
            "lib/python3.12/ensurepip",
            "lib/itcl4.3.9",
            "lib/tcl9",
            "lib/tcl9.0",
            "lib/tk9.0",
            "lib/python3.12/site-packages/pip",
            "lib/python3.12/site-packages/setuptools",
            "lib/python3.12/site-packages/pkg_resources",
            "lib/python3.12/site-packages/_distutils_hack",
            "lib/python3.12/site-packages/distutils-precedence.pth",
            "lib/python3.12/lib-dynload/_tkinter.cpython-312-darwin.so",
        ):
            p = py / rel
            if p.exists() or p.is_symlink():
                candidates.append(p)
        for pattern in (
            "lib/libtcl*.dylib",
            "lib/libtk*.dylib",
            "lib/python3.12/site-packages/pip-*.dist-info",
            "lib/python3.12/site-packages/setuptools-*.dist-info",
            "bin/pip", "bin/pip3", "bin/pip3.12",
            "bin/idle3", "bin/idle3.12",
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
                        or p.name == "_tkinter.cpython-312-darwin.so")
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
        self.collect_native()           # dylib seeds, loaders, exes, gio module
        self.rewrite_all()              # install_name_tool + ad-hoc signing
        self.install_typelibs()
        self.compile_schemas()
        self.install_icons()
        self.write_pixbuf_cache()
        self.install_dbus_files()
        self.verify_locale_and_data()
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
                        help="python-build-standalone install_only.tar.gz")
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument("--no-prune", action="store_true",
                        help="skip conservative pruning of Tk/Tcl and pip")
    parser.add_argument("--no-sign", action="store_true",
                        help="skip ad-hoc codesign (files will not run on arm64)")
    args = parser.parse_args()

    Collector(args.prefix, args.app, args.python_archive, args.repo,
              sign=not args.no_sign, prune=not args.no_prune).run_all()


if __name__ == "__main__":
    main()
