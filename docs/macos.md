# Running Hamster natively on macOS

Hamster runs natively on macOS with the Quartz GDK backend — no X11 or
XQuartz involved. Verified end-to-end with **MacPorts** on macOS 27 (arm64):
CLI, D-Bus service activation, GTK4 GUI (overview, add, preferences),
GSettings persistence, translations and exports all work. The **Homebrew**
path follows the same architecture and is documented from the current
formula sources; feedback from Homebrew users is welcome.

No source changes are needed: hamster is pure Python + PyGObject/GTK4 +
pycairo + dbus-python + sqlite3. All macOS-specific issues are in the
surrounding platform plumbing (packages, session bus, dconf shared memory).

> **Ready-made app:** if you just want to run Hamster on Apple Silicon, use the
> DMG from [GitHub Releases](https://github.com/projecthamster/hamster/releases) —
> see ["macOS (DMG)"](../README.md#macos-dmg) in the README. This guide is for
> building from source with MacPorts or Homebrew.

## Architecture on macOS

```
hamster (CLI/GUI, GtkApplication)
   │  D-Bus session bus (launchd socket-activated dbus-daemon)
   ├── org.gnome.Hamster        → hamster-service   → SQLite (~/.local/share/hamster/hamster.db)
   └── org.gnome.Hamster.GUI    → windows (overview / add / edit / preferences)
GSettings (org.gnome.Hamster)   → dconf backend     → ~/.config/dconf/user
```

Data locations follow the XDG defaults (GLib treats macOS as UNIX):
database in `~/.local/share/hamster/hamster.db`, settings in
`~/.config/dconf/user`.

## Package manager equivalents

In the commands below, `$PREFIX` is your package manager's prefix:
`/opt/local` for MacPorts, `$(brew --prefix)` for Homebrew
(`/opt/homebrew` on Apple Silicon, `/usr/local` on Intel).

| Need            | MacPorts                        | Homebrew                     |
|-----------------|---------------------------------|------------------------------|
| GTK4 (Quartz)   | `gtk4 +quartz`                  | `gtk4` (Quartz-only on macOS)|
| PyGObject       | `py312-gobject3`                | `pygobject3`                 |
| pycairo         | `py312-cairo`                   | `py3cairo`                   |
| D-Bus           | `dbus`                          | `dbus`                       |
| dbus-python     | — (use pip)                     | — (use pip)                  |
| Settings store  | `dconf` (build workaround)      | — (source build or keyfile)  |
| Build tools     | `intltool` `itstool` `gettext`  | `intltool` `itstool` `gettext` |
| Icons           | `adwaita-icon-theme`            | `adwaita-icon-theme`         |
| Python ≥ 3.10   | `python312`                     | `python@3.14`                |

Neither package manager ships dbus-python; it is installed with pip in
step 2. Homebrew has no dconf formula; see step 1b.

## 1a. Dependencies — MacPorts

```bash
sudo port install gtk4 +quartz py312-gobject3 py312-cairo \
                  intltool itstool adwaita-icon-theme
```

- `+quartz` is the native macOS backend (conflicts with `+x11`).
- Any supported Python works if the matching `pyXY-gobject3` /
  `pyXY-cairo` ports exist; 3.12 is the verified combination.
- `dconf` (persistent settings) needs a workaround: the old 0.26.1
  Vala-generated code fails with recent clang, where
  `-Wincompatible-function-pointer-types` is an error by default:

  ```bash
  sudo port install dconf configure.cflags='-Os -Wno-error=incompatible-function-pointer-types'
  ```

  (`configure.cflags-append` does not take effect; full replacement does.)
  Without dconf, GSettings falls back to the memory backend and preferences
  do not persist — or use the keyfile backend (step 6).

## 1b. Dependencies — Homebrew

```bash
brew install gtk4 pygobject3 py3cairo dbus intltool itstool \
             adwaita-icon-theme gettext python@3.14
```

- Homebrew's `gtk4` builds with `-Dmacos-backend=true -Dx11-backend=false`
  on macOS, i.e. Quartz-only — no variant needed.
- `pygobject3` and `py3cairo` are built for Homebrew's supported Pythons
  (currently 3.14 and 3.15); use one of those for the venv in step 2.
- **dconf**: there is no formula. Either build it from source (full
  fidelity, including change notifications):

  ```bash
  brew install meson ninja pkgconf
  curl -LO https://download.gnome.org/sources/dconf/0.40/dconf-0.40.0.tar.xz
  tar xf dconf-0.40.0.tar.xz && cd dconf-0.40.0
  meson setup build --prefix="$PREFIX" -Dman=false -Dbash_completion=false -Dvapi=false
  meson compile -C build && meson install -C build
  cd ..
  ```

  Release tarballs ship pre-generated C, so Vala is not needed. If the same
  clang function-pointer error as above appears, add
  `-Dc_args='-Wno-error=incompatible-function-pointer-types'` to
  `meson setup`. The install places the GIO module in
  `$PREFIX/lib/gio/modules` and the `ca.desrt.dconf` D-Bus service file in
  `$PREFIX/share/dbus-1/services`, where the session bus finds both.

  Or skip dconf and use GLib's built-in keyfile backend (step 6) — simpler,
  with one caveat.

## 2. Python environment

Apple's system python3 is too old (hamster needs ≥ 3.10). Create a venv
that sees the package manager's GTK bindings:

```bash
# MacPorts
/opt/local/bin/python3.12 -m venv --system-site-packages .venv
# Homebrew (3.15 works too; must match a version pygobject3 was built for)
"$(brew --prefix)/bin/python3.14" -m venv --system-site-packages .venv

source .venv/bin/activate
PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" pip install dbus-python
```

dbus-python ≥ 1.3 uses PyGObject for the GLib main loop, so no dbus-glib is
needed. Verify the native backend (in a GUI session):

```bash
python -c "import gi; gi.require_version('Gtk','4.0'); from gi.repository import Gdk; print(Gdk.Display.get_default())"
# → GdkMacosDisplay
```

## 3. Build and install

```bash
./waf configure --prefix="$PREFIX" build
./waf install                          # Homebrew: prefix is user-writable
sudo .venv/bin/python ./waf install    # MacPorts: /opt/local is root-owned
```

- `msgfmt`, `intltool-merge`, `itstool` and `glib-compile-schemas` must be
  on PATH (`$PREFIX/bin`).
- The icon-cache post-install hook calls `gtk-update-icon-cache`, but GTK4
  ships the tool as `gtk4-update-icon-cache`. If the hook warns, run it
  manually (with sudo on MacPorts):

  ```bash
  gtk4-update-icon-cache -q -f -t "$PREFIX/share/icons/hicolor"
  ```

- waf computes PYTHONDIR via sysconfig; with framework Python builds (both
  MacPorts and Homebrew) the package can land in the venv's site-packages
  rather than `$PREFIX/lib/python3.x/site-packages`. Harmless as long as
  the installed scripts use the venv python (step 4).

## 4. Make installed scripts activatable

launchd starts the session bus with a minimal PATH
(`/usr/bin:/bin:/usr/sbin:/sbin`), so the installed `#!/usr/bin/env python3`
shebangs would resolve to Apple's old python. Point them at the venv
(prefix the command with sudo on MacPorts):

```bash
sed -i '' "1s|.*|#!$PWD/.venv/bin/python3|" \
    "$PREFIX/bin/hamster" \
    "$PREFIX/libexec/hamster/hamster-service" \
    "$PREFIX/libexec/hamster/hamster-windows-service"
```

Caveat: this hardcodes the checkout path. Moving the repo or recreating the
venv requires re-running this (or create a dedicated venv in a stable
location).

## 5. D-Bus session bus

Both package managers build dbus with launchd support: the session bus is
socket-activated, and their libdbus finds the launchd socket automatically,
so **no `DBUS_SESSION_BUS_ADDRESS` is needed** in client environments.

MacPorts (once):

```bash
launchctl enable gui/$(id -u)/org.freedesktop.dbus-session
launchctl bootstrap gui/$(id -u) /Library/LaunchAgents/org.freedesktop.dbus-session.plist
```

(`sudo port load dbus` does the equivalent via MacPorts startup items.)

Homebrew (once):

```bash
brew services start dbus
```

The bus scans `$PREFIX/share/dbus-1/services`, where `waf install` placed
`org.gnome.Hamster.service` — the service auto-activates on first use
(~1 s cold start measured).

`dbus-run-session` does **not** work with these dbus builds (the default
session config listens on the launchd socket). For an isolated test bus:

```bash
dbus-daemon --session --fork --nopidfile --address="unix:path=$TMPDIR/test-bus"
DBUS_SESSION_BUS_ADDRESS="unix:path=$TMPDIR/test-bus" python3 -m unittest
```

## 6. Settings persistence and slow volumes

With dconf installed, GSettings persists to `~/.config/dconf/user` and
change notifications propagate between processes.

**Slow-volume pitfall (both package managers):** dconf puts its shared
memory file in `g_get_user_runtime_dir()/dconf`, which on macOS falls back
to `~/.cache`. If `~/.cache` lives on an external or network volume (e.g. a
symlink to a disk that spins down), the first `open()` of the shm file can
block past the D-Bus activation timeout; the daemon then kills the service
and clients see `org.freedesktop.DBus.Error.NoReply`. A `sample` of the
stuck service shows:

```
pygobject_init → dconf_engine_watch_fast → dconf_shm_open → open (blocked)
```

Fix: keep the runtime directory on the internal disk.

```bash
mkdir -p ~/.local/run && chmod 700 ~/.local/run
```

1. For D-Bus-activated services, give the bus agent an `XDG_RUNTIME_DIR`
   environment variable so all activated services share it:

   - MacPorts: edit `/Library/LaunchAgents/org.freedesktop.dbus-session.plist`
     (sudo), then reload:

     ```bash
     sudo /usr/libexec/PlistBuddy \
         -c 'Add :EnvironmentVariables dict' \
         -c "Add :EnvironmentVariables:XDG_RUNTIME_DIR string $HOME/.local/run" \
         /Library/LaunchAgents/org.freedesktop.dbus-session.plist
     launchctl bootout gui/$(id -u)/org.freedesktop.dbus-session
     launchctl bootstrap gui/$(id -u) /Library/LaunchAgents/org.freedesktop.dbus-session.plist
     ```

     A MacPorts dbus upgrade may overwrite the plist; re-apply if needed.
   - Homebrew: edit `~/Library/LaunchAgents/homebrew.mxcl.dbus.plist`
     (user-owned, no sudo; `brew services` may regenerate it on restart).
   - Package-manager-agnostic alternative: point `Exec=` in
     `$PREFIX/share/dbus-1/services/org.gnome.Hamster.service` at a small
     wrapper that exports `XDG_RUNTIME_DIR` before exec'ing the real
     service.

2. For GUI/CLI launched from a terminal, export it in the shell profile so
   all processes share the same shm path (otherwise dconf change
   notifications don't propagate between GUI and service):

   ```bash
   export XDG_RUNTIME_DIR="$HOME/.local/run"
   ```

**Homebrew without dconf — keyfile backend:** GLib ships a built-in keyfile
GSettings backend that needs no extra packages:

```bash
export GSETTINGS_BACKEND=keyfile
```

It persists to `~/.config/glib-2.0/settings/keyfile` (verified working).
Caveat: no cross-process change notifications — a running service won't
pick up preference changes until restarted. Set the variable for every
hamster process (shell profile, and the activation wrapper/plist above).
For full fidelity, build dconf from source (step 1b).

## Running

```bash
hamster              # overview window (service auto-activates)
hamster start "writing docs" -20
hamster current
hamster list
hamster stop
hamster export tsv
```

Development (uninstalled) mode also works: start
`python3 src/hamster-service.py` on a session bus, then
`python3 src/hamster-cli.py`; schemas are compiled automatically from
`data/`.

Tests: compile the test schema once, then run the suite with a session bus
available:

```bash
mkdir -p build/test-schemas
cp data/org.gnome.hamster.gschema.xml build/test-schemas/
glib-compile-schemas build/test-schemas
GSETTINGS_SCHEMA_DIR="$PWD/build/test-schemas" python3 -m unittest
```

109 tests, all passing on macOS 27/arm64 (MacPorts).

## Known limitations

- **Help**: the Help menu needs a Mallard reader (`yelp`), unavailable on
  macOS; it will fail to open. Everything else works.
- **GNOME Shell extension**: not applicable.
- **Single-instance guard**: `hamster-service` exits if `org.gnome.Hamster`
  is already owned on *its* session bus — don't mix a dev service on a
  private bus with the installed one and expect them to share state.
- First GUI launch after a cold start can take a few seconds (GTK import).
- No desktop notifications are used by hamster, so the missing
  `org.freedesktop.Notifications` daemon on macOS is a non-issue.

## Uninstall / revert

```bash
# installed files (sudo on MacPorts)
./waf uninstall    # or: sudo .venv/bin/python ./waf uninstall

# session bus
launchctl bootout gui/$(id -u)/org.freedesktop.dbus-session   # MacPorts
brew services stop dbus                                      # Homebrew

# packages
sudo port uninstall dconf adwaita-icon-theme itstool intltool \
                    py312-gobject3 py312-cairo gtk4            # MacPorts
brew uninstall gtk4 pygobject3 py3cairo dbus intltool itstool \
               adwaita-icon-theme                              # Homebrew

# user data and venv
rm -rf .venv ~/.local/share/hamster ~/.config/dconf ~/.local/run
```
