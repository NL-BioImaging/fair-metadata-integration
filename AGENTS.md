# Working conventions for this repo

Rules for working on fair-metadata-integration (FMI) itself, distilled from recurring feedback across sessions here
and in the tools that use it. Follow these when making changes here.

## What depends on FMI
- FMI is a library other tools call: fair-segmentation, muvis-align, biomero-converter and bilayers-auto-container
  (and the Bilayers containers built from it). A change is done when they still work with it, not when FMI's own
  tests pass: see the `fmi-change-round` skill for checking them against a branch.
- Keep the public API backward compatible: every name in `__init__.py`'s `__all__` keeps its signature. A new
  argument gets a default that keeps the old behaviour. Internal helpers (not exported) may change freely; check the
  tools do not import one before removing it.
- Raise a tool's FMI requirement only when it needs the new behaviour in the crates it writes. A change only in
  packaging or ingest (which the tools do not call) needs no new requirement; their lock files follow a release.

## Code
- Put behaviour every crate shares in the common inner function, not in one of the public create functions:
  `build_ro_crate` for what every crate gets (licence, record file, `isPartOf`, investigation), `stamp_crate` for
  stamping a nested crate, `add_data_entity` / `add_data_group` for describing data. `create_ro_crate` and
  `create_zarr_ro_crate` add only their own part.
- Check what a change claims to follow (a profile, a spec) against that source itself, not a proxy such as a
  validator's copy or another tool's output.
- Docstrings name arguments in *italics* and other functions as :func:`name`; the docs site shows those as code.
- Lines up to 120 characters. Comments explain why, in one or two lines; never what changed or which task it was.
- No single-letter names, comprehension variables included. Avoid `continue`: invert the condition instead.

## Testing
- `pytest` runs the whole suite in seconds: run it all before every commit.
- Fold a new check into the existing test of the same scenario (`tests/test_package.py` for packaging,
  `tests/test_zarr_crate.py` for stores, `tests/test_metadata_integration.py` for run crates) rather than a new
  small test per behaviour. A new test file only for a new module.
- Check that a new or changed test fails on the old code (e.g. in a temporary checkout of `main`), so it tests the
  change.

## Docs
- The README is the one source of the user docs: the docs site's pages include their parts of it
  (`docs/index.md`, `docs/usage.md`, `docs/development.md`), and the API reference comes from the docstrings.
  Update the README with every user-facing change, and the usage skill `skills/fair-metadata-integration/SKILL.md`
  with it; that skill is for people *using* FMI, not a guide to this repo.
- `docs/fair-metadata-integration.md` is the design, the plan and its to-do list: update it in the same change,
  cross off a to-do when it is done, and keep its diagram (`docs/diagrams/metadata-flow.mmd`) in step. It is not on
  the docs site.
- `mkdocs build --strict` must pass (the docs workflow runs it on every pull request). See the skill for the README
  writing rules the site needs, and for rendering and checking a diagram.
- Do not add Markdown or MkDocs packages for layout: the exact look of the site is not essential.

## Skills
- `.claude/skills/fmi-change-round/` is the procedure for a change here: checking the tools against a branch,
  the docs, the diagrams and a release. Read its `SKILL.md` when making a change.
- `skills/fair-metadata-integration/` is the skill for people *using* FMI, published as a Claude Code plugin
  (`.claude-plugin/`). Keep it in step with user-facing changes.

## Releases
- No release, and no suggesting one, until every to-do of the round is done, including follow-ups found on the way,
  so the tools' requirements, locks and container images are updated once. Raise likely follow-ups while still on
  the branch.
- A follow-up found after a release that breaks nothing waits for the next release; docs-only changes never need
  one.
- The version comes from the git tag (setuptools-scm); a GitHub release publishes it to PyPI.

## Working in a round
- Once a plan is agreed, do every item of it, in every repo in scope, before reporting; then ask once about the
  outward steps (push, pull requests, merge, release). Do not end each step with a new list of what is left.
- Ask before anything outward-facing: pushing, opening or merging a pull request, releasing, changing repository
  settings.

## Git
- Code changes on a branch, with a pull request, merged with a merge commit. Docs-only changes (README, `docs/`,
  diagrams, the skill) are committed straight to `main`.
- Small, focused commits whose message says why, not a changelog of what.
