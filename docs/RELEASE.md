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
python3 -m unittest tests.test_i18n_template -v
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
the current tree it exits 0 with the optional informational notice
(`developer-info-missing`).

### Flatpak build and bundle

CI commands:

```bash
flatpak remote-add --user --if-not-exists --from flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak-builder --user --install-deps-from=flathub --assumeyes --repo=build/flatpak/repo build/flatpak/tmp data/org.gnome.Hamster.flatpak.yml
VERSION=$(python src/hamster/version.py)
mkdir -p dist
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo build/flatpak/repo "dist/Hamster-$VERSION.flatpak" org.gnome.Hamster
flatpak --user -y install "dist/Hamster-$VERSION.flatpak"
```

Local install variant from `README.md`:

```bash
flatpak remote-add --user --if-not-exists --from flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak-builder --force-clean --user --install-deps-from=flathub --assumeyes --install \
    build/flatpak/app data/org.gnome.Hamster.flatpak.yml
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

- Update `NEWS.md`: rename the top `## Unreleased changes` heading to
  `## Changes in X.Y.Z (YYYY-MM-DD)`. For 3.1.0 only, replace `(unreleased)`
  in `## Changes in 3.1.0 (unreleased)` with the release date; for 3.0.3,
  commit `71d0f711` changed `## Changes in 3.0.3 (unreleased)` to
  `## Changes in 3.0.3 (2023-11-19)`.
- Set `src/hamster/VERSION` to the release version without the `v` prefix
  (for example `3.1.0`); for 3.1.0 it is already `3.1.0`. For 3.0.3,
  commit `71d0f711` changed `unreleased` to `3.0.3` (commit `5fa173e8` set
  the current 3.1.0 tree to `3.1.0`).
- Both are now enforced: `python3 maintenance/release.py check X.Y.Z`
  requires the dated `## Changes in X.Y.Z (YYYY-MM-DD)` heading to be the
  first `## ` heading in `NEWS.md` and `src/hamster/VERSION` to match, and
  `notes X.Y.Z` extracts the section for the release notes. The section
  must not be empty, undated, duplicated, or have an invalid date.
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
- Recommend a dry run before tagging:
  `gh workflow run release.yml --ref master` (the `dry_run` input
  defaults to true; it runs the checks, notes extraction, reset rehearsal
  and Flatpak build without publishing).
- Commit and merge the release PR. For 3.0.3 this was PR #742 with release
  commit `71d0f711` ("Release v3.0.3").

### 2.2 Create and push the tag

```bash
git tag -s v3.1.0 -m "Release 3.1.0"
git push origin v3.1.0
```

`-s` creates a GPG-signed annotated tag (signing implies an annotated tag).
Tag the release PR merge commit on `master`, before merging anything
else (for 3.0.3 the signed tag points at merge commit `198ebe2a`, not at
the individual release commit `71d0f711`).

Pushing the tag publishes the release: `.github/workflows/release.yml`
builds and tests the Flatpak from the tagged commit and creates the GitHub
release with the NEWS section and the bundle. Lightweight or unsigned tags
are rejected by the workflow. A signed tag that GitHub cannot verify (for
example `v3.0.3`, reported as `unknown_key`) only produces a warning.

Prerelease tags are also supported: `vX.Y-rcN`, `vX.Y.Z-rcN`,
`vX.Y-betaN`/`vX.Y-beta`, and `vX.Y-alphaN`/`vX.Y-alpha` (for example
`v3.1-rc1`). The artifact and tag version is the tag without `v` (for
example `3.1-rc1`), and `src/hamster/VERSION` must carry that same version
so source tarballs and distro builds report it. NEWS is checked against
the base release version (for example `3.1.0`). For prerelease tags the
workflow accepts an undated `## Changes in X.Y.Z (unreleased)` heading,
marks the GitHub release as a prerelease, and skips the post-release reset
PR.

The `bundle` job also creates `hamster-X.Y.Z.tar.gz` (a `git archive` of
the tagged commit with top-level directory `hamster-X.Y.Z/`) and its
`.sha256` checksum, mirroring the GitHub tag archive. `publish` attaches
both as convenience assets.

### 2.3 Build the artifact and publish the GitHub release

The release workflow (`.github/workflows/release.yml`) runs jobs `check` ->
`bundle` -> `publish` -> `reset`:

- `check`: parses the mode, verifies the signed annotated tag, extracts
  the NEWS section into the `release-notes` artifact and, for final
  releases, rehearses the reset (checking the second run is idempotent).
  Prerelease tags check and extract notes for the base version with
  `--prerelease` and skip the reset rehearsal.
- `bundle`: checks the version compiled into the tree matches the tag,
  builds the Flatpak, verifies the version compiled into `defs.py`, runs
  the sandbox test suite, exports `Hamster-X.Y.Z.flatpak` with its
  `.sha256` checksum, tries to install it and uploads the `release-bundle`
  artifact. For tags it also creates the source archive and checksum and
  uploads the `release-source` artifact.
- `publish`: for a tag push (or dispatch with `dry_run=false`), creates
  the GitHub release for the tag with the NEWS section as notes and the
  bundle, its checksum, the source tarball and its checksum attached.
  Prerelease tags create a
  GitHub prerelease (and mark an existing release as prerelease on rerun).
  A maintainer who wants to edit the notes first can prepare a draft
  release for that tag by hand; the workflow then only attaches missing
  assets and leaves the release (and its notes) as-is.
- `reset`: proposes the post-release reset PR (see 2.4) for final
  releases; prerelease tags skip this job.

Pull requests touching the workflow or release script, and dispatches with
`dry_run=true`, run only `check` and `bundle`; `publish` and `reset` are
skipped.

Recovery if a run fails:

1. Use "Re-run failed jobs" on the workflow run; existing artifacts and a
   prepared/draft release are reused without overwriting notes.
2. Or dispatch the workflow for the tag:
   `gh workflow run release.yml --ref vX.Y.Z -f dry_run=false` (dispatch
   requires the workflow to have run once, or to be on `master`).
3. Or publish by hand: build and test the Flatpak from the tagged commit
   with the commands in section 1 so `src/hamster/version.py` reports
   `X.Y.Z` and produces `dist/Hamster-X.Y.Z.flatpak`, create the notes file
   from the NEWS section, then:

   ```bash
   gh release create vX.Y.Z --verify-tag --title vX.Y.Z \
       --notes-file notes.md dist/Hamster-X.Y.Z.flatpak
   ```

   `--verify-tag` is required so `gh` does not create a missing unsigned
   tag.

### 2.4 Post-release reset

After a final release is published, the workflow's `reset` job checks out
`master`, resets `NEWS.md` and `src/hamster/VERSION` on branch
`release-reset-X.Y.Z`, and opens a pull request titled "Prepare tree for
development again". Prerelease tags do not run this job. Review and merge
that PR:

- It prepends `## Unreleased changes` at the top of `NEWS.md` and sets
  `src/hamster/VERSION` back to `unreleased` (no trailing newline).
- If `master` gained NEWS entries under the released heading after
  the tag, the job warns and notes in the PR body that they must be moved
  to `## Unreleased changes`.
- If an existing `release-reset-X.Y.Z` branch is found it is left
  unchanged (never force-pushed).

Manual fallback, on `master`:

```bash
python3 maintenance/release.py reset X.Y.Z
git commit -am "Prepare tree for development again"
```

(For 3.0.3 this was commit `9eb80bc4`.) The script resets a tree whose top
`NEWS.md` heading is the dated release heading for `X.Y.Z` and whose
`VERSION` is `X.Y.Z` (or `unreleased`), and is idempotent once
`## Unreleased changes` and `unreleased` are in place. It refuses the
undated 3.1.0 development heading (`## Changes in 3.1.0 (unreleased)`,
commit `5fa173e8`); date it first as in 2.1.

Creating the reset PR with `GITHUB_TOKEN` requires the repository setting
Settings > Actions > General > "Allow GitHub Actions to create and approve
pull requests". If PR creation is refused, the `reset` job prints a compare
URL in the step summary and fails so it is visible. Pull requests opened
with `GITHUB_TOKEN` may not start CI automatically: closing and reopening
the PR starts it.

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
- **Translations**: issue #608 says the translation steps are unresolved;
  3.0.2 did not touch translated strings, and mwilck referenced work in #559.
  `po/` contains 66 `.po` files plus `LINGUAS`, `POTFILES.in`,
  `POTFILES.skip`, `wscript`, and `its/`; `po/wscript` uses `intltool_po` with
  `appname = 'hamster'`. Generating the template and merging a catalog are
  documented in `po/README.md` (checked by `tests.test_i18n_template`); see
  TODO #741 ("update/refactor translations and i18n"). Open question: whether
  and how to refresh `.po` files before a release.
- **Flatpak improvements (#743), deferred app ID alignment (#725), and
  generated NEWS (#607)**: #744 now automates the Flatpak
  build/validation, the GitHub release with the NEWS section, and the
  post-release reset PR (the canonical reset pattern is `## Unreleased
  changes` plus `VERSION` = `unreleased`, enforced by
  `maintenance/release.py`; the repository's branch for releases and resets
  is `master`, and signed annotated tags are required). #743's manifest
  alignment, AppStream metadata and README documentation are addressed.
  #725 (app ID mismatch) is deferred: Flathub rejects app-ID renames that do
  not change the domain portion, so the Flatpak ID remains
  `org.gnome.Hamster` and the manifest mirrors Flathub's
  `rename-desktop-file`/`rename-icon` and `DBusActivatable` workaround.
  #607 (automating NEWS generation) is still open. The Flatpak manifest
  hardcodes runtime `org.gnome.Platform//51`, and
  `data/org.gnome.Hamster.metainfo.xml.in` uses a fake release date
  `1980-01-01` (the comment says Flatpak ignores the entry otherwise).
- **Dispatching the release workflow**: the workflow's "Run workflow"
  button in the Actions UI is available because the workflow file is on
  the default branch (`master`). Dispatch from the CLI
  (`gh workflow run release.yml --ref ...`) also works once the workflow
  has run at least once on any ref.
- **AppStream validation**: `appstreamcli validate
  data/org.gnome.Hamster.metainfo.xml.in` validates the `.in` template (as
  used in commit `d5d575a7`); whether the generated
  `org.gnome.Hamster.metainfo.xml` should also be validated after a build is
  not documented.
