# Hamster v3.1.0 TODO

Open topics slated for the next release, roughly ordered for sequential
implementation. This list comes from the release-planning discussion in
#748 and the v3.1 milestone.

When an item is completed and merged, delete it from this file and add
its user-facing change to the `## Changes in 3.1.0` section in
`NEWS.md`.

## 1. Core input and parser consistency

- [ ] #753 — commas in activity lead to strange behavior.
- [ ] #757 — `#` cannot be used reliably in the description field in the add-activity window.
- [ ] #758 — forbid commas in activity/category fields in the add/update activity window.

## 2. User-facing fixes and v3.1 milestone

- [ ] #627 / PR #630 — adding activities in retrospect is very hard.
- [ ] PR #702 — fix facttree touchpad scrolling on Wayland (changes requested).
- [ ] #501 — overview truncates activity titles.
- [ ] #457 — more control over the stats area height.
- [ ] #77 — hide empty days in overview / mark day as start/end point.
- [ ] #361 — search dialog should not search within `fact_index.id`.
- [ ] #313 — Fedora: cannot drag time to select an interval.

## 3. Release and developer tooling

- [ ] #744 — GitHub workflow improvements: action versions, duplicate push/pull_request runs, and release automation.
- [ ] #743 — Flatpak improvements: align manifest with Flathub, provides/content_rating, `--install-deps-from=flathub`, and README documentation.
- [ ] #725 — app IDs do not match (coordinate with #743).
- [ ] #745 — allow running without an installed GSettings schema.
- [ ] #746 / PR #751 — replace running services (`--replace`; draft `--replace-all` PR needs the daemonization/GLib design resolved).
- [ ] PR #690 — update `org.gnome.Hamster.GUI.metainfo.xml` (verify against #743 and #773; finish or close).

## 4. Documentation and project process

- [ ] #660 — installation flow is non-trivial and unclear.
- [ ] #608 — document and improve the release process.
- [ ] #611 — better document the project state.
- [ ] #585 — repository policies.
- [ ] #607 — automate NEWS generation.

## 5. Larger refactors (not blockers for a short release)

- [ ] #740 — investigate and eventually replace the waf build system.
- [ ] #741 — update/refactor translations and i18n.

## 6. Feature PRs needing review or decisions

- [ ] PR #720 — add `resume` and `continue` commands.
- [ ] PR #616 / PR #617 — alternative and JSON export formats (decide on the approach).
- [ ] PR #626 — add external activities feature (large and stale; re-evaluate).
- [ ] PR #631 — restore shutdown.

## Release-day checklist

- [ ] Run clean build, tests, flake8, AppStream validation and Flatpak build.
- [ ] Replace `unreleased` in the `NEWS.md` 3.1.0 heading with the release date.
- [ ] Create and push a signed annotated tag `v3.1.0` on the release commit.
- [ ] Publish the GitHub release and attach `Hamster-3.1.0.flatpak`.
- [ ] Post-release reset on master/development branch: add a fresh `## Unreleased changes` heading and set `src/hamster/VERSION` back to `unreleased`.
