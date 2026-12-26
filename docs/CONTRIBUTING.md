# Contributing to Hamster

Contributions of all kinds are welcome: bug reports, feature requests,
documentation improvements and code changes. This document describes the
repository policies currently used by the project, based on the proposal in
issue #585.

## Where to start

- **Report bugs and request features** in the
  [issue tracker](https://github.com/projecthamster/hamster/issues). Search
  the existing issues first to see whether the topic has been raised
  already.
- **Discuss and ask questions** in an issue. See
  [Issues and triage](#issues-and-triage) for how questions are handled.
- **Make changes** by opening a pull request against the `hamster-next`
  branch, as described below.
- **Release process:** maintainers should see
  [docs/RELEASE.md](RELEASE.md) for the release checklist and tooling.

## Development branch and pull requests

Development happens on the `hamster-next` branch. All changes should go
through pull requests; pull requests should target `hamster-next`.

Direct pushes to `hamster-next`, and certainly force pushes to it, are not
allowed. Branch protection is intended to enforce this; enabling and
verifying it in the repository settings is a maintainer action.

A pull request does not need to be perfect before it is opened. Opening a
work-in-progress pull request early is a good way to get feedback, and small
or partial contributions are welcome.

## Review rules

A pull request can be merged when it has two accepting reviews. This
includes:

- the person doing the merge, and
- reviews from community members without repository write access.

For small or trivial changes, just one review can be sufficient. Likewise,
for a pull request from the maintainer team, just one review can be
sufficient, so that a pull request can be merged with only two maintainers
involved.

Reviewers should review the change as a whole: correctness, clarity,
consistency with the project, and whether the commit history is clean enough
to merge.

## Commit guidelines

- Use clear commit messages that explain what the change does and why.
- Keep commits clean and atomic: do not mix unrelated changes in the same
  commit. A pull request may contain several commits, each doing one thing.
- If a pull request addresses an issue, add a line such as
  `Closes: #123` at the end of the commit message so that the issue is
  closed automatically when the pull request is merged.

It is fine to work in whatever way is convenient and then split the changes
into atomic commits afterwards. Tools such as `git add -p` and `git add -i`
(for staging only parts of a file) or `git gui` (a graphical interface for
the same) make this easy without disrupting your editing flow.

## Iterating on a pull request

While a pull request is under review, update it as follows:

- You can add new commits with regular pushes. This is the easiest approach
  and is preferred over closing the pull request and opening a new one.
- You can also rewrite the commits in the pull request and force push the
  branch, for example after rebasing or cleaning up history. Use
  `git push --force-with-lease` on your own pull request branch; force
  pushing to `hamster-next` is never allowed.
- Rebasing and rewriting the history of a pull request is acceptable and
  encouraged to keep the final history clean. Where possible, *adding*
  fixup commits rather than immediately rewriting older commits can make
  reviewing easier; the fixup commits are then squashed just before the
  pull request is merged.

You do not need to be a Git expert to contribute. It is very much
acceptable to push incremental changes and ask the maintainers to clean up
the history before merging if needed. Maintainers might also push small
changes or cleanups to your pull request branch directly; this should not
be taken negatively.

## Merging

Before a pull request is merged:

1. Any fixup commits should be squashed, if this has not already been done
   by the submitter.
2. It is often useful to rebase the pull request on top of `hamster-next`.

Merging is done with a regular merge commit. This makes explicit which
commits belong together in the pull request and records a reference to the
pull request in the history.

## Issues and triage

- Issues should mostly be about bugs and feature requests. An issue should
  remain open as long as the bug is present or there is an intention to
  implement the requested feature.
- Issues asking for help or containing questions are welcome, but they are
  usually closed rather quickly once answered. Discussion can continue on a
  closed issue, so closing does not mean the conversation has to stop.
- Previously reported issues that are duplicated should be closed with a
  comment saying that they are duplicates and pointing to the previous
  issue.

## Questions

If anything in this document is unclear, or you have a suggestion for
improving it, please open an issue or a pull request in this repository.
