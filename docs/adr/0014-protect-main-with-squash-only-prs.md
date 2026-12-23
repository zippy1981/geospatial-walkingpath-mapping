# 0014. Protect `main` and merge only squashed pull requests

- **Status:** Accepted
- **Date:** 2026-12-23

## Context

`main` should always be releasable, with a history that is easy to read and revert. The
project has a single maintainer, so requiring a reviewer would block every change.

## Decision

- A repository ruleset named `Protect main` covers the default branch, with no bypass
  actors, so it applies to administrators too:
  - changes arrive only through a pull request;
  - squash is the only allowed merge method, and history must be linear;
  - force pushes and deleting the branch are blocked.
- No approving reviews are required.
- Merge commits and rebase merging are also turned off in the repository settings.
- Status checks are not required, because the workflows use `paths` filters. A required
  check from a workflow that didn't run stays pending and blocks the pull request.

## Alternatives considered

- **Classic branch protection.** Rulesets are its replacement, and can restrict the merge
  method per branch.
- **Required status checks.** Worth adopting if the `paths` filters are removed or an
  always-running gate job is added.

## Consequences

- Each pull request becomes exactly one commit on `main`.
- GitHub will not stop a pull request with failing checks from being merged. Check that
  CI is green first.
- These are repository settings, not files, so a fork or a new repository must recreate them.
