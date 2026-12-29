# Hamster v3.1.0 TODO

Open topics slated for the next release, roughly ordered for sequential
implementation. This list comes from the release-planning discussion in
#748 and the v3.1 milestone.

When an item is completed and merged, delete it from this file and add
its user-facing change to the `## Changes in 3.1.0` section in
`NEWS.md`.

## 1. Core input and parser consistency

## 2. User-facing fixes and v3.1 milestone

- [ ] #776 — `StopOrRestartTracking` D-Bus method emits duplicate `FactsChanged` signals when restarting an activity; remove the redundant signal in `storage.py` and add a regression test.

## 3. Release and developer tooling

- [ ] #725 — app IDs do not match; deferred: keep Flatpak ID `org.gnome.Hamster`, app-ID alignment with `org.gnome.Hamster.GUI` deferred because Flathub rejects renames that do not change the domain portion of the app ID; keep the Flathub desktop/icon rename workaround.
- [ ] #767 — vendored waflib extras (`genpybind`, `cross_gnu`) import the removed `pipes` module; replace with `shlex.quote` or drop unused extras.

## 4. Documentation and project process

- [ ] #611 — better document the project state.
- [ ] #607 — automate NEWS generation.

## 5. Larger refactors (not blockers for a short release)

- [ ] #740 — investigate and eventually replace the waf build system.
- [ ] #741 — update/refactor translations and i18n.

## Release-day checklist

- [ ] Run clean build, tests, flake8, AppStream validation and Flatpak build.
- [ ] Replace `unreleased` in the `NEWS.md` 3.1.0 heading with the release date.
- [ ] Create and push a signed annotated tag `v3.1.0` on the release commit.
- [ ] Publish the GitHub release and attach `Hamster-3.1.0.flatpak`.
- [ ] Post-release reset on master/development branch: add a fresh `## Unreleased changes` heading and set `src/hamster/VERSION` back to `unreleased`.
