# Release process

This document describes the release practice currently used for Hamster 3.x.
It is based on the `Release-day checklist` in `TODO.md` (used for the 3.1.0
release), the 3.0.3 release commits (`71d0f711`, `9eb80bc4`, tag `v3.0.3`),
the CI workflow in `.github/workflows/testing.yml`, and the notes in issue
#608. Where practice is inconsistent or undecided, it is listed under
[Known caveats and open questions](#known-caveats-and-open-questions).

## 1. Pre-release checks

Run these from the repository root on the commit that will be released (or on
the release PR branch), with the build and test dependencies installed (see
`README.md`; CI installs them on Ubuntu 22.04 and 24.04).

### Clean build and install

```bash
./waf configure build
( umask 0022 && sudo ./waf install; )
```

CI runs `./waf configure build` followed by `sudo ./waf install`. The waf
build directory is `build/`; start from a clean checkout (or remove `build/`)
for a clean build.

### Tests

Full suite (as documented in `README.md`):

```bash
python3 -m unittest
```

CI runs the full suite under Xvfb and a D-Bus session, with test locales
generated first:

```bash
sudo locale-gen de_DE.UTF-8 ru_RU.UTF-8 ja_JP.UTF-8 ar_EG.UTF-8
xvfb-run -a dbus-launch python3 -m unittest
```

Targeted examples:

```bash
python3 -m unittest tests.test_stuff -v
xvfb-run -a python3 -m unittest tests.test_gtk4_smoke
```

Tests inside the Flatpak sandbox (CI):

```bash
xvfb-run -a dbus-launch flatpak-builder --run build/flatpak/tmp data/org.gnome.Hamster.flatpak.yml python3 -m unittest
```

### Lint

```bash
flake8 --count --show-source --statistics
```

Expected result: 0 errors (the CI `flake8` job runs the same command).

### AppStream validation

```bash
appstreamcli validate data/org.gnome.Hamster.metainfo.xml.in
```

This validates the template file (the command used in commit `d5d575a7`). On
the current tree it exits 0 with informational notices
(`content-rating-missing`, `developer-info-missing`).

### Flatpak build and bundle

CI commands:

```bash
flatpak remote-add --user --if-not-exists --from flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub org.gnome.Platform//51 org.gnome.Sdk//51
flatpak-builder --repo=build/flatpak/repo build/flatpak/tmp data/org.gnome.Hamster.flatpak.yml
VERSION=$(python src/hamster/version.py)
mkdir -p dist
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo build/flatpak/repo "dist/Hamster-$VERSION.flatpak" org.gnome.Hamster
flatpak --user -y install "dist/Hamster-$VERSION.flatpak"
```

Local install variant from `README.md`:

```bash
flatpak-builder --force-clean --user --install \
    build/flatpak data/org.gnome.Hamster.flatpak.yml
```

The manifest is `data/org.gnome.Hamster.flatpak.yml` (runtime
`org.gnome.Platform//51`) and uses `sources: type: dir path: ".."`, so run it
from the repository root. `VERSION` comes from `src/hamster/version.py`; on
the release tag it yields the version without the leading `v` (for example
`3.1.0`). CI uses `python`; `README.md` uses `python3`.

## 2. Release-day steps

These are the `Release-day checklist` items from `TODO.md`, expanded with the
commands and commits used for 3.0.3.

### 2.1 Prepare the release commit / PR

- Update `NEWS.md`: replace `unreleased` in the top heading with the release
  date, for example `## Changes in 3.1.0 (unreleased)` becomes
  `## Changes in 3.1.0 (YYYY-MM-DD)`. For 3.0.3, commit `71d0f711` changed
  `## Changes in 3.0.3 (unreleased)` to `## Changes in 3.0.3 (2023-11-19)`.
- Set `src/hamster/VERSION` to the release version without the `v` prefix
  (for example `3.1.0`). For 3.0.3, commit `71d0f711` changed `unreleased` to
  `3.0.3`. Note that the current 3.1.0 development tree already contains
  `3.1.0` (commit `5fa173e8`).
- No other hardcoded version locations remain:
  - `wscript` calls `src/hamster/version.py` to obtain `VERSION`.
  - `src/hamster/version.py` uses the installed `defs.py` (generated from
    `src/hamster/defs.py.in` with `@VERSION@`), otherwise
    `git describe --tags --always --dirty=+`, otherwise
    `src/hamster/VERSION`.
  - `data/org.gnome.Hamster.metainfo.xml.in` uses `@VERSION@`, substituted by
    waf.
  - `.bumpversion.cfg` was removed in `7b51320c`; there are no meson files.
  - The release version is therefore carried by `NEWS.md`,
    `src/hamster/VERSION`, and the git tag.
- Commit and merge the release PR. For 3.0.3 this was PR #742 with release
  commit `71d0f711` ("Release v3.0.3").

### 2.2 Create and push the tag

```bash
git tag -s v3.1.0 -m "Release 3.1.0"
git push origin v3.1.0
```

`-s` creates a GPG-signed annotated tag (signing implies an annotated tag).
Tag `v3.0.3` is a signed annotated tag whose message contains the release
notes. For 3.0.3 the tag points at the release PR merge commit `198ebe2a`,
not at the individual release commit `71d0f711`.

### 2.3 Build the artifact and publish the GitHub release

- Build the Flatpak from the tagged commit so `src/hamster/version.py`
  reports `3.1.0` and produces `dist/Hamster-3.1.0.flatpak` (see the Flatpak
  commands above).
- Publish the GitHub release for tag `v3.1.0`, using the NEWS changelog as the
  release notes (issue #608 notes that the release message was written on
  GitHub, including the full changelist from NEWS, and that a draft release
  was prepared alongside the release PR), and attach
  `Hamster-3.1.0.flatpak`.
- There is no release automation yet; see #744.

### 2.4 Post-release reset

On the development branch, after the release:

- Add a fresh `## Unreleased changes` heading at the top of `NEWS.md`. For
  3.0.3, commit `9eb80bc4` added it before the previous release heading.
- Set `src/hamster/VERSION` back to `unreleased`. For 3.0.3, commit
  `9eb80bc4` changed `3.0.3` to `unreleased`. The file currently has no
  trailing newline.
- Commit the reset. For 3.0.3 this was commit `9eb80bc4` ("Prepare tree for
  development again").
- Note: the 3.1.0 development branch currently uses
  `## Changes in 3.1.0 (unreleased)` and `VERSION` = `3.1.0` (commit
  `5fa173e8`), not the `## Unreleased changes` / `unreleased` pattern from the
  TODO checklist. See the open questions below.

## 3. Known caveats and open questions

- **Version source and fallback**: `src/hamster/VERSION` is only a fallback
  when `git describe` is unavailable (for example in a tarball). In a git
  checkout, `git describe --tags --always --dirty=+` wins. On the current
  development tip before a `v3.1.0` tag exists, `python3
  src/hamster/version.py` prints a `3.0.3-<n>-g<hash>` development version,
  not `3.1.0`. Build release artifacts from the tagged commit or from a
  tarball with `VERSION` set.
- **Tag vs tarball `v` prefix**: issue #608 noted that building from a git
  tag reported `v3.0.2` while building from a tarball reported `3.0.2`.
  `src/hamster/version.py` now strips a leading `v` (commit `e9a6a357`);
  verify this on the next release.
- **Historical version locations**: before PR #738, the version was
  duplicated in `.bumpversion.cfg`, `src/hamster/__init__.py`, and `wscript`
  (see 3.0.2 commit `a82f1556`). Commits `5fd8ae20`, `5dc10748`, `99cef056`,
  and `7b51320c` moved the fallback version to `src/hamster/VERSION` and
  centralized detection in `src/hamster/version.py`. Confirm no new hardcoded
  version appears before a release.
- **Post-release reset inconsistency**: the TODO checklist says to add
  `## Unreleased changes` and reset `VERSION` to `unreleased` (as done for
  3.0.3 in `9eb80bc4`), but the 3.1.0 development branch uses
  `## Changes in 3.1.0 (unreleased)` and `VERSION` = `3.1.0` (`5fa173e8`).
  Decide which pattern is canonical.
- **Translations**: issue #608 says the translation steps are unresolved;
  3.0.2 did not touch translated strings, and mwilck referenced work in #559.
  `po/` contains 66 `.po` files plus `LINGUAS`, `POTFILES.in`,
  `POTFILES.skip`, and `wscript`; `po/wscript` uses `intltool_po` with
  `appname = 'hamster'`. No documented `msgmerge`/`intltool-update` release
  step exists; see TODO #741 ("update/refactor translations and i18n"). Open
  question: whether and how to refresh `.po` files before a release.
- **Tag signing policy**: the TODO checklist requires a signed annotated tag;
  `v3.0.3` is signed annotated, but older tags (for example `v3.0.2`,
  `v3.0.1`, `v3.0`) are lightweight and unsigned. Issue #608 comments discuss
  signing but record no strict policy. Open question: require signing for all
  future release tags?
- **Tag target**: `v3.0.3` points at the release PR merge commit `198ebe2a`,
  while the release commit is `71d0f711`. Clarify whether to tag the merge
  commit or the release commit.
- **Branch**: the TODO checklist says to do the post-release reset on the
  "master/development branch". Current development work is on `hamster-next`
  (`origin/hamster-next` at `7d2e2162`), while `master` is behind
  (`origin/master` at `6a7f77e5`). Clarify which branch is canonical for
  releases.
- **Release automation and Flatpak**: #744 covers release automation (reset
  the tree, create the GitHub release with NEWS content and the Flatpak) and
  workflow improvements; #743 covers Flatpak improvements (aligning the
  manifest with Flathub, `--install-deps-from=flathub`, app IDs #725); #607
  covers automating NEWS generation. None are implemented yet. The Flatpak
  manifest hardcodes runtime `org.gnome.Platform//51`, and
  `data/org.gnome.Hamster.metainfo.xml.in` uses a fake release date
  `1980-01-01` (the comment says Flatpak ignores the entry otherwise).
- **AppStream validation**: `appstreamcli validate
  data/org.gnome.Hamster.metainfo.xml.in` validates the `.in` template (as
  used in commit `d5d575a7`); whether the generated
  `org.gnome.Hamster.metainfo.xml` should also be validated after a build is
  not documented.
