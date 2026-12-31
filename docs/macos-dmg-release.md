# Plan: Hamster.dmg — native macOS release bundle

Status: **proposal** (no implementation yet). Builds on `docs/macos.md`
(the verified native-run guide) and the existing release tooling in
`maintenance/release.py`.

## 1. Goal and scope

Ship a self-contained `Hamster.app` inside `Hamster-<version>-arm64.dmg`:

- **Apple Silicon only** (arm64; no Intel/x86_64 slice, no universal2).
  Note: arm64 binaries run on M1–M4 alike — there is no practical
  "M4-exclusive" gate. The real gates are arm64 + macOS version.
- **macOS 27.0+**: `LSMinimumSystemVersion=27.0`,
  `MACOSX_DEPLOYMENT_TARGET=27.0`, built against the macOS 27 SDK.
- **Zero external dependencies** on the target machine: no MacPorts,
  Homebrew, Xcode, or system D-Bus. Everything (Python, GTK4 Quartz stack,
  D-Bus, dconf, icons, schemas, translations) lives inside the bundle.
- Drag-to-Applications install. **v1 ships ad-hoc signed** (maintainer
  decision 2026-12-27): no project-owned Developer ID membership exists,
  and personal credentials will not be placed in CI. Gatekeeper therefore
  requires a one-time approval: System Settings → Privacy & Security →
  Open Anyway (macOS 15+ removed the right-click → Open bypass). Developer
  ID signing + notarization remain the target state once the project has
  its own membership; the pipeline keeps them as optional stages.
- Same data locations as the source guide for v1
  (`~/.local/share/hamster/hamster.db`, dconf settings), so DMG and
  source installs share data. Native `~/Library` paths are a later option.

Out of scope for v1: Intel, macOS < 27, Mac App Store (sandboxing would
conflict with the private bus and XDG paths), in-app help viewer,
auto-update (Sparkle), native data-path migration.

## 2. Problem inventory

Why this is more than `waf install` into a folder:

| Problem | Detail |
|---|---|
| Python runtime | Apple's python3 is 3.9; MacPorts/brew Pythons are prefix-bound. Need a relocatable CPython. |
| Native extensions | `gi` (PyGObject), `cairo`, `dbus` are compiled against /opt/local (or Cellar) dylibs. |
| ~30 dylibs | GTK4 Quartz closure has absolute install names (`/opt/local/lib/...`); all must be copied and rewritten. |
| Runtime-loaded resources | typelibs, GIO modules (dconf backend, pixbuf loaders), GSettings schemas, icon themes, `.ui` files, locale `.mo`, DB/report templates — found via env vars, not install names. |
| D-Bus architecture | hamster needs a session bus + `hamster-service` (+ `dconf-service`). A bundle must not depend on, or collide with, a system bus. |
| Baked absolute paths | `defs.DATA_DIR` is substituted by waf at install time; a draggable app must resolve data relative to itself. |
| Signing | arm64 requires valid signatures; hardened runtime + notarization need entitlements for libffi/ctypes closures. |
| Slow-volume pitfall | dconf shm must not land on `~/.cache` if that is an external volume (see macos.md §6) — the bundle controls this by construction. |

## 3. Bundle architecture

```
Hamster.app/Contents/
  Info.plist                  # org.gnome.Hamster, LSMinimumSystemVersion 27.0,
                              # CFBundleIconFile Hamster.icns, category productivity
  MacOS/
    Hamster                   # small compiled launcher (env setup + exec python)
  Resources/
    python/                   # python-build-standalone CPython 3.12 (relocatable)
      bin/python3.12
      lib/python3.12/site-packages/   # hamster, gi, cairo, dbus
    lib/                      # relocated dylibs (GTK4 closure, dbus, dconf, ...)
      gio/modules/            # libdconfsettings.so, pixbuf loaders as needed
    girepository-1.0/         # Gtk-4.0, Gdk-4.0, Gio/GLib/GObject-2.0, Pango*, ...
    bin/                      # dbus-daemon, dconf-service, hamster-service,
                              # hamster-windows-service, hamster (CLI)
    share/
      glib-2.0/schemas/       # compiled org.gnome.Hamster schema
      icons/{Adwaita,hicolor}/
      hamster/                # *.ui, hamster.db template, report_template.html, art/
      locale/                 # hamster .mo files
      dbus-1/services/        # org.gnome.Hamster*.service, ca.desrt.dconf.service
    etc/dbus-1/session.conf   # private-bus config (servicedir inside bundle)
```

Launcher responsibilities (compiled C stub preferred; shell script OK for
spikes):

1. Resolve `CONTENTS` relative to its own Mach-O path (relocatable).
2. Export the environment (all bundle-relative):

   | Variable | Value |
   |---|---|
   | `GI_TYPELIB_PATH` | `Resources/girepository-1.0` |
   | `GIO_MODULE_DIR` | `Resources/lib/gio/modules` |
   | `GDK_PIXBUF_MODULE_FILE` | regenerated `loaders.cache` (bundle paths) |
   | `GSETTINGS_SCHEMA_DIR` | `Resources/share/glib-2.0/schemas` |
   | `XDG_DATA_DIRS` | `Resources/share` (icons, schemas fallback) |
   | `GTK_EXE_PREFIX` / `GTK_DATA_PREFIX` | `Resources` |
   | `HAMSTER_DATA_DIR` | `Resources/share` (new override, §5) |
   | `XDG_RUNTIME_DIR` | `~/Library/Caches/org.gnome.Hamster/run` (internal disk by construction) |
   | `DBUS_SESSION_BUS_ADDRESS` | private bus socket (§4) |
   | `PATH` | `Resources/bin` first |

3. Start/reuse the private session bus (§4), then exec
   `Resources/python/bin/python3.12 Resources/bin/hamster overview`.
4. On normal GUI exit: leave the private bus running for CLI use and reuse
   it on the next launch; services auto-activate on demand.
   `hamster --exit-all` quits the GUI/services and stops the private bus;
   with no live bus it exits without starting one.

Pango uses the CoreText backend on Quartz — system fonts, no fontconfig
or font files to bundle. librsvg is bundled for SVG icons.

## 4. D-Bus strategy: persistent private session bus

The bundle ships `dbus-daemon` and runs its **own** session bus, isolated
from any MacPorts/brew bus:

- Socket at `$XDG_RUNTIME_DIR/bus` (fixed path → single-instance across
  launches). Launcher probes the socket: alive → reuse the bus and let
  GtkApplication activate remotely; dead/stale → spawn
  `dbus-daemon --session --config-file=Resources/etc/dbus-1/session.conf
  --address=unix:path=$XDG_RUNTIME_DIR/bus --fork --print-pid`.
- `session.conf`: `<servicedir>` inside the bundle, default-allow policy
  (it is a private bus), no launchd listen (plain unix socket).
- `hamster-service` and `dconf-service` auto-activate via the bundled
  service files on demand. The launcher leaves the private bus running for
  CLI use after a normal exit and reuses it on the next launch;
  `hamster --exit-all` quits the GUI and services and stops the private
  bus. If no private bus is alive, `--exit-all` exits without starting one.
  Crash leftovers are handled by the stale-socket probe.
- `XDG_RUNTIME_DIR` under `~/Library/Caches` keeps dconf shm on the
  internal disk — the slow-volume activation stall from macos.md §6
  cannot occur.

Spike to verify: `GtkApplication(register_session=True)` against a bus
without `org.gnome.SessionManager` — expected to degrade to a warning;
if not, gate it behind bundle mode (small source change).

Future simplification (not v1): an in-process storage mode that drops
D-Bus entirely for the bundle (the WSL2 fallback branch is prior art).

## 5. Source changes required (small, upstreamable)

1. **Relocatable data dir** (~10 lines): honor a `HAMSTER_DATA_DIR`
   environment override before `defs.DATA_DIR` in
   `lib/configuration.py` (RuntimeStore), `lib/i18n.py` (locale dir) and
   `storage/db.py` (template fallback). The launcher sets it; source and
   package installs are unaffected. (Rewriting defs.py at first launch is
   rejected: it would break the code signature.)
2. **Possible**: `register_session` guard (§4 spike outcome).
3. No other changes: the code is already portable (verified in macos.md).

## 6. Build pipeline

New scripts in `maintenance/macos-bundle/` + `justfile` recipes
(`just macos-bundle`, `just macos-dmg`, `just macos-notarize`), mirroring
the flatpak recipe pattern. Stages:

0. **Prereqs (build machine)**: the MacPorts stack from macos.md (source
   of binaries), Xcode/CLT with macOS 27 SDK, optionally a Developer ID
   certificate + notarytool credentials. This machine already qualifies
   (macOS 27.3.1, SDK 27.3, clang 21).
1. **Fetch CPython**: python-build-standalone
   `cpython-3.12.16+20261215-aarch64-apple-darwin-install_only.tar.gz`
   (pin tag + sha256; 3.12 matches the verified py312-gobject3/py312-cairo
   ABI). Relocatable by design.
2. **Collect the dylib closure**: seed list (libgtk-4, glib/gobject/gio/
   gmodule, pango/pangocairo/pangocoretext, cairo(+gobject), gdk-pixbuf,
   graphene, epoxy, harfbuzz, fribidi, rsvg, intl, dbus-1, dconf libs,
   ffi, pcre2, png/jpeg-turbo/tiff, ...) plus the three Python extension
   `.so`s; walk `otool -L` recursively, copy into `Resources/lib`,
   rewrite every install name and id to
   `@executable_path/../Resources/lib/...`. (`macdylibbundler` is an
   alternative; a ~200-line Python script is transparent and auditable.)
3. **Python extensions**: copy MacPorts' `gi` (pure-python + `_gi*.so`),
   `cairo`, `dbus` (bindings + pure-python) from
   `/opt/local/lib/python3.12/site-packages`, rewrite their dylib
   references into the bundle. Fallback if relocation misbehaves:
   pip-build the three against bundled headers/libs.
4. **Resources**: typelibs; `glib-compile-schemas`; Adwaita + hicolor
   icons (prune sizes to cut weight); `.mo` files from `build/po`;
   `.ui`, DB template, report template, art from `data/`; hamster package
   from a waf staging install; `dbus-daemon`, `dconf-service`, service
   files; regenerate `loaders.cache` with bundle-relative loader paths.
5. **Bundle identity**: Info.plist; `Hamster.icns` from
   `data/art/scalable/org.gnome.Hamster.GUI.svg` (rsvg-convert → iconset →
   iconutil); compiled launcher.
6. **Sign inside-out**: codesign every dylib/executable, then the bundle;
   `--options runtime` with entitlements
   `com.apple.security.cs.allow-unsigned-executable-memory` (libffi
   closures) and `com.apple.security.cs.disable-library-validation`
   (bundled third-party libs). v1 uses ad-hoc (`-s -`) throughout;
   Developer ID is a drop-in replacement for `-s -` when available.
7. **DMG**: `hdiutil create -format UDZO` with an `/Applications` symlink
   (create-dmg for background/layout polish); sign the DMG.
8. **Notarize + staple (deferred — requires Developer ID)**:
   `xcrun notarytool submit --wait`, then `xcrun stapler staple` on both
   app and DMG. Skipped in v1 (ad-hoc); no credentials needed.
9. **Verify** (§8), checksums, release notes via
   `python3 maintenance/release.py notes <version>`.

Versioning: integrate with `maintenance/release.py check` (NEWS.md +
VERSION) before bundling; Info.plist `CFBundleShortVersionString` from
the same version. Tag `v<version>` triggers the release workflow.

## 7. CI (GitHub Actions)

- Runner: **`xcode-27` arm64 label** — macOS 27 with Xcode 27 SDK, GA
  since Sept 2026 (matches the deployment target; build hardware is M1,
  which is fine for producing arm64 binaries).
- Dependency source in CI: **Homebrew bottles** (`gtk4` is Quartz-only,
  `pygobject3`, `py3cairo`, `dbus`, `dconf` from source per macos.md,
  `adwaita-icon-theme`) — faster than MacPorts in CI; the collection
  script takes the prefix as a parameter so MacPorts (local) and brew (CI)
  share one code path.
- **No secrets**: v1 CI builds and ad-hoc-signs without any credentials
  (maintainer decision). Notarization stays out of CI until the project
  owns a Developer ID membership.
- Workflow: on `v*` tag → build → ad-hoc sign → DMG → attach DMG +
  sha256 to the GitHub Release (notes from `release.py`), with the
  Gatekeeper Open Anyway note in the release body. Prerelease tags
  (`vX.Y-rcN`, `vX.Y.Z-rcN`, `vX.Y-betaN`, `vX.Y-alphaN`) check NEWS
  against the base version and `VERSION` against the tag version, and
  publish the release as a GitHub prerelease.

## 8. Verification (definition of done)

- `otool -L` audit: **zero** references to `/opt/local`, `/usr/local`
  or Cellar paths in any bundled Mach-O.
- `codesign --verify --deep --strict` passes after launch. v1 (ad-hoc):
  `spctl -a -vv` rejects as expected — verify the one-time override on a
  quarantined copy (System Settings → Privacy & Security → Open Anyway;
  terminal alternative: xattr -dr com.apple.quarantine). (Notarized target state:
  `spctl` passes, `stapler validate` passes.)
- Clean-room test: macOS 27 VM (or fresh user account) **without**
  MacPorts/Homebrew — mount DMG, drag to Applications, launch:
  overview renders, add/stop/list work, preferences persist across
  restarts, export works, `hamster --exit-all` quits GUI/services and stops
  the private bus, running it with nothing active starts no bus, and a
  second launch restarts cleanly.
- `lipo -info` shows arm64 only; Info.plist minimum system version 27.0.
- Unit suite passes inside the bundle environment (109 tests).

## 9. Milestones and effort (rough, part-time)

| Milestone | Content | Estimate |
|---|---|---|
| M0 spikes | dylib relocation + extensions in a scratch .app; private bus lifecycle/single-instance; register_session behavior; libffi entitlements under notarization | 2–4 days |
| M1 local bundle | full pipeline stages 0–5 + ad-hoc signing; clean-room smoke test | 3–5 days |
| M2 distribution | ad-hoc signed DMG, Gatekeeper user instructions, quarantine-override test (§6.6–8; notarization deferred) | 1–2 days |
| M3 automation | justfile recipes, CI workflow, tag-triggered releases | 2–3 days |
| M4 docs | README "macOS (DMG)" install section, macos.md cross-links, release notes | 1 day |

## 10. Risks

- **Relocation depth**: glib/gtk have a few compiled-in paths; all known
  ones are env-overridable (§3), but the otool audit + clean-room test are
  the backstop. Fallback: build the stack from source with a bundle
  prefix (jhbuild/meson) — more work, same outcome.
- **Notarization of libffi/Python**: entitlements above are the standard
  practice; spike early (M0) to avoid late surprises.
- **Private-bus edge cases**: stale sockets after crashes, logout with
  windows open — covered by the stale-socket probe and `hamster --exit-all`
  (which stops the private bus); needs tests.
- **Bundle size**: expect ~150–250 MB uncompressed, ~60–100 MB DMG.
  Icon pruning and stripped Python (`install_only_stripped`) reduce it.
- **CI runner drift**: `xcode-27` label is new; pin image versions and
  cache the brew setup.

## 11. Decisions (resolved 2026-12-27)

1. **Signing: ad-hoc for v1.** No project-owned Apple Developer membership
   exists (the maintainer is not Account Holder of the cadastre team and
   will not lend personal credentials to CI). Users approve once via
   System Settings → Privacy & Security → Open Anyway (macOS 15+ flow). Developer ID + notarization become possible when the project
   owns a membership; CI stays credential-free until then.
2. **Python 3.12** for the bundle (matches the verified stack) — confirmed.
3. **XDG data locations for v1** (shared with source installs) — confirmed;
   native `~/Library/Application Support` migration is a follow-up.
