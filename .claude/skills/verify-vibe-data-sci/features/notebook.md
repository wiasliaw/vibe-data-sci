# Notebook delivery

`run_notebook.py` converts a jupytext `.py` to `.ipynb` and runs every cell in a fresh IPython process, then writes `logs/notebook_<stem>.json`.

## Sub-features

- `nb-run`: outputs (streams, tables, figures) are saved into the `.ipynb`.
- `nb-fail`: the first failing cell is reported with index, first lines, error name and message.
- `nb-holdout`: a notebook that mentions `holdout` is refused.
- `nb-stage8`: `delivered` requires the record's hashes to match the delivered files.

## How to get to it (user POV)

Stage 8, or "make a notebook that reproduces this".

## Driving it with verify-vibe-data-sci

- **Live.** In a project made by init, `live.py` with "Run exactly `<py> <plugin>/skills/notebook/scripts/run_notebook.py notebooks/x.py`". The record shows `"ok": true`.
- **Evals.** `notebook_reruns` re-runs every delivered notebook after the agent finishes.

## Gotchas

- A Jupyter kernel cannot start when the Claude Code sandbox is on (TCP and Unix socket binds are denied); that is why the runner uses IPython directly (DECISIONS 89, 108).
