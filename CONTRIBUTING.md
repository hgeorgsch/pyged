# Contributing to pyged

This is a single-maintainer project; the policies below exist so
that the rules are written down and enforced by tooling, not
remembered by convention (the CosmoSim model, scaled down).

## Working language

English is the working language for code, documentation, issues,
commit messages, and reports.  Genealogical *content* (names,
places, notes in GEDCOM data and rendered vault pages) stays in
its own language - Norwegian nynorsk in the maintainer's tree -
and is never translated by tooling.

## Design criterion

The markdown vault is a faithful GEDCOM editor: GEDCOM and the
vault are two representations of one database, and editing
either must stay lossless.  Every change that edits or
transforms data must preserve the four invariants pinned in the
README (no model conversion; no silent loss; byte-exact
reconstruction; standard-YAML equivalence).  New behaviour lands
with tests that prove it - the unittest suite is the executable
form of the criterion:

    PYTHONPATH=src python3 -m unittest discover \
        -s src/pyged/tests -t src -v

## Data edits vs. tool edits

Two kinds of change, kept strictly separate:

- **Tool changes** happen here, on `opencode/*` branches,
  reviewed through pull requests to `master`.
- **Genealogy data edits** never touch the code: master-side
  GEDCOM edits go through evidence-card patches
  (`python3 -m pyged.mkpatch CARD -g master.ged`), vault-side
  edits through the `refresh` loop.  The patch card is committed
  next to the data it changed - the intent, the change, and the
  verification log travel together.

## Branches and pull requests

- `master` is always releasable; all changes arrive via PR with
  the CI suite green.
- Work branches are short-lived and named `opencode/<topic>`.
- Never force-push `master`; never push a data repository's
  branch from a tooling change.

## Releases

1. Bump `version` in `pyproject.toml` on master.
2. Tag the release commit `vX.Y.Z` and push the tag.
3. The `release` workflow runs the suite, builds once, and
   publishes: an exact `vX.Y.Z` tag goes to PyPI and creates the
   GitHub release (after the upload succeeds); anything else -
   `vX.Y.ZbN`, `vX.Y.ZrcN`, or a mistyped tag - degrades to
   TestPyPI, never PyPI.

One-time prerequisites, already noted in the workflow headers:
trusted publishing configured on PyPI/TestPyPI, and GitHub
Pages enabled with Source "GitHub Actions" for the docstrings
documentation.
