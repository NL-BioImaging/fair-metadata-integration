---
name: fmi-change-round
description: Carry a change to fair-metadata-integration through to the tools that use it - check the change against fair-segmentation, muvis-align, biomero-converter and bilayers-auto-container from the branch, update the README, design doc, diagrams and docs site, and prepare a release. Use when changing FMI's behaviour or API, editing its docs or diagrams, or before releasing it.
---

# A change round in fair-metadata-integration

The order of a round: change and test FMI on a branch, check every tool against the branch, update the docs with the
code, then (only when every to-do is done) release and update the tools.

## 1. The change in FMI

- Find where the behaviour belongs: in the common inner function both create functions use (`build_ro_crate`,
  `stamp_crate`, `add_data_entity`), not in just one of them. List what of the public API it touches, and keep each
  exported signature as it is.
- Add its checks to the existing test of that scenario, then check they fail on the old code:
  ```bash
  git worktree add <scratch>/fmi-main main      # a throwaway checkout of the old code
  cp tests/test_package.py <scratch>/fmi-main/tests/
  (cd <scratch>/fmi-main && pytest tests/test_package.py)   # must fail
  git worktree remove --force <scratch>/fmi-main
  ```
  Run it inside the checkout: `pyproject.toml`'s `pythonpath = ["src"]` puts the current folder's `src` first,
  ahead of any `PYTHONPATH`, so pointing `PYTHONPATH` at the old code still tests the branch.
- `pytest` (the whole suite, seconds) before each commit.

## 2. The tools, against the branch

The tools are sibling checkouts (`../fair-segmentation`, `../muvis-align`, `../biomero-converter`,
`../bilayers-auto-container`), each with its own environment. Put FMI's `src` first on the path, so each runs its
own tests against the branch without reinstalling, and confirm which FMI it imported:

```bash
FMI=<path to this repo>/src
PYTHONPATH="$FMI" <the tool's python> -c "import fair_metadata_integration as f; print(f.__file__)"
PYTHONPATH="$FMI" <the tool's python> -m pytest -q
```

- fair-segmentation: its pixi `dev` environment (`pixi run -e dev python ...`).
- bilayers-auto-container: its `.venv`; muvis-align and biomero-converter: their own conda or pixi environment
  (one that has FMI's dependencies installed).
- A tool's test that fails on the branch is either a regression (fix FMI) or a test pinning old behaviour (update
  the tool, in the same round). Search the tools for any FMI helper the change renames or removes:
  `grep -rn "<name>" ../<tool>/src`.
- Decide per tool whether it needs the new version: only if the crates it writes change. Raise its requirement in
  its `pyproject.toml` only then.

## 3. The docs

- **README**: every user-facing argument, behaviour and command. It is the docs site's source, so:
  - keep linked sections on the same site page (`docs/usage.md` holds Usage up to Development), as `#anchor` links
    do not cross pages;
  - a bullet that follows an item's further paragraph needs a blank line before it, and an image's alt text one
    line, or the site renders them wrong;
  - link the design doc by its GitHub URL (it is not on the site);
  - check that every exported name is described and every function it names exists:
    ```python
    import pathlib, fair_metadata_integration as f
    readme = pathlib.Path('README.md').read_text(encoding='utf-8')
    print([n for n in f.__all__ if n not in readme])
    ```
- **The usage skill** `skills/fair-metadata-integration/SKILL.md`: the entry points, examples and pitfalls; run
  its examples in a scratch folder after a change to them.
- **The design doc** `docs/fair-metadata-integration.md`: cross off the to-do, update the design text.
- **The site**: `pip install -r docs/requirements.txt`, then `mkdocs build --strict` (or `mkdocs serve` to look).
  It deploys from `main` by the docs workflow.

## 4. Diagrams

Mermaid sources in `docs/diagrams/`, rendered to PNG (the README and site show the PNG):

```bash
python docs/diagrams/render_mermaid.py docs/diagrams/metadata-flow.mmd
python docs/diagrams/render_mermaid.py docs/diagrams/overview.mmd --width 2600 --height 1400
```

Always open the PNG and look for crossing lines, cut-off labels and boxes out of place before committing. What
steers Mermaid's layout:
- **Edge order**: declaring an edge later can route it round others (that removed a crossing in metadata-flow).
- **Node order** inside a subgraph sets their vertical order; `--->` (a longer edge) moves its source a column
  further left, e.g. to line inputs up in one column.
- **Edges between nodes of one subgraph** make Mermaid lay that subgraph out on its own, and edges from outside then
  cross it; draw a relation as a flow through the nodes rather than as side links.
- **Nested subgraphs** clip each other's titles: use one subgraph, and keep a subgraph title on one line (or a few
  short lines) no wider than its content.
- `linkStyle N` counts edges in declaration order from 0: renumber every `linkStyle` after adding, removing or
  reordering an edge. A start arrowhead (`<-.`) is a syntax error in this Mermaid version.
- Labels wrap where you put `<br/>`: break lists yourself rather than leave Mermaid to cut mid-list.

## 5. Release

Only when every to-do of the round is done in every repo (FMI and the tools), and merged:

1. Create a GitHub release with the next tag (`v0.N.0`) on `main`: the publish workflow tests, builds and uploads
   it to PyPI (a manual run of it is a dry run to TestPyPI).
2. Then, per tool: update its lock file (e.g. fair-segmentation's `pixi.lock`) and, if it needs the new behaviour,
   its requirement; rebuild the Bilayers container images after bilayers-auto-container's requirement changes.
3. Put back any doc sentence held back until the release (e.g. one that names the new version).
