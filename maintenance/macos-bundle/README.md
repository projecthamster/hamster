# macOS bundle pipeline

Scripts that build the self-contained, ad-hoc signed `Hamster.app` and
`Hamster-<version>-arm64.dmg` for macOS 27+ (Apple Silicon).  Plan and
decisions: `docs/macos-dmg-release.md`; packages/session bus details:
`docs/macos.md`.

| File | Stage |
|---|---|
| `collect.py` | Fetch relocatable CPython, rewrite/collect the dylib closure, bundle Python extensions + typelibs + schemas + icons + D-Bus/dconf files, stage hamster, write Info.plist/launcher, audit. |
| `sign.py` | Inside-out code signing (`--hardened` adds runtime + libffi/dyld entitlements). Defaults to ad-hoc `-`. |
| `dmg.py` | Stage `Hamster.app` + `/Applications` symlink, create UDZO DMG, sign it, write `.sha256`. |

## Local release (MacPorts)

Prerequisites: the MacPorts stack and `.venv` from `docs/macos.md` §1a–§2.
The CPython archive is looked up in `build/macos/`
(`cpython-3.12.16+20261215-aarch64-apple-darwin-install_only.tar.gz`); the
`--python-version` must match the `py312-gobject3`/`py312-cairo` ABI (default
3.12).

```bash
just VERSION=3.0.4 macos-release   # release.py check -> bundle -> sign -> dmg
# or: VERSION=3.0.4 just macos-release
```

Individual recipes (defaults reproduce the MacPorts build):

```bash
just macos-bundle                  # collect.py --prefix /opt/local --python-version 3.12 --app build/macos/Hamster.app
just macos-sign                    # sign.py --app ... --hardened --identity -
just macos-dmg                     # dmg.py --app ... --version 3.0.3-dev --identity -
```

Variables can be overridden on the command line or via the environment:
`VERSION`, `PREFIX` (default `/opt/local`), `PYTHON_VERSION` (default `3.12`),
`APP` (default `build/macos/Hamster.app`), `IDENTITY` (default `-`).

Outputs: `build/macos/Hamster.app`,
`build/macos/Hamster-<version>-arm64.dmg` and `.sha256`.  `collect.py` ends
with an audit that must report 0 prefix references, 0 baked bundle paths and
only `arm64` Mach-O files.

## CI release (Homebrew, credential-free)

`.github/workflows/macos-dmg.yml` runs on `xcode-27` (arm64 macOS 27; fallback
label `macos-26`).  It installs Homebrew bottles, builds dconf 0.40.0 from
source into the Homebrew prefix, downloads CPython 3.14.11
python-build-standalone (sha256 pinned), runs `collect.py`/`sign.py` with
`python@3.14` (Homebrew's `pygobject3`/`py3cairo` ABI), builds and signs the
DMG, and uploads `macos-dmg` (DMG + `.sha256`).

- **Tag release** on `v<version>` (final tags, matching `release.yml`):
  builds, verifies `NEWS.md`/`VERSION` with `release.py check`, and attaches
  the DMG + checksum to the GitHub Release with the release notes plus the
  Gatekeeper "Open Anyway" instructions.  The existing flatpak release
  workflow also runs on the tag; the macOS job adds its assets and appends
  the Gatekeeper section if the release already exists.
- **Dev build**: Actions → "macOS DMG" → Run workflow, or

  ```bash
  gh workflow run macos-dmg.yml --ref <branch> -f version=3.0.3-dev
  ```

  Only the workflow artifact is uploaded (no GitHub Release).

No secrets are used: signing is ad-hoc in both local and CI paths.

## Ad-hoc signing now, Developer ID later

`sign.py` and `dmg.py` take `--identity` (default `-`, ad-hoc).  When the
project owns a Developer ID membership, pass it without touching the
pipeline:

```bash
just IDENTITY="Developer ID Application: ..." macos-sign
just IDENTITY="Developer ID Application: ..." VERSION=3.0.4 macos-dmg
```

Notarization/staping (`xcrun notarytool submit --wait`, `xcrun stapler
staple`) is deferred per `docs/macos-dmg-release.md` §6.8 and §11; there is
no CI credential plumbing for it.  v1 users approve the first launch once in
System Settings → Privacy & Security → Open Anyway (macOS 15+ flow).

## Known-untested notes

- The Homebrew/CI path has not been executed locally (the maintainer machine
  only has MacPorts): the first `xcode-27` workflow run validates the brew
  prefix layout (pixbuf loaders, `dconf-service` in `libexec`, GIR files,
  `python@3.14` site-packages) and the pinned CPython 3.14 archive.
- The unit suite in the bundle environment is best-effort in CI
  (`continue-on-error`): the runner has no GUI session, so a display test
  may fail; the DMG build does not depend on it.
- The Homebrew venv step assumes `pygobject3`/`py3cairo` are built for
  `python@3.14`; if Homebrew moves to 3.15, update `PYTHON_VERSION`,
  `PYTHON_PATCH`, `PBS_SHA256`, and `collect.py`'s `PBS_PYTHON_PATCH`.
