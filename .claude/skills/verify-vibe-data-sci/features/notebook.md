# Notebook delivery

The executor runs a file under `notebooks/` with `run_notebook.py` inside its sandbox: it converts a jupytext `.py` to `.ipynb`, runs every cell in a fresh IPython process, and writes `notebook.json` in the run dir (DECISIONS 141, 142).

## Sub-features

- `nb-run`: outputs (streams, tables, figures) are saved into the `.ipynb`.
- `nb-fail`: the first failing cell is reported with index, first lines, error name and message.
- `nb-holdout`: a notebook that mentions `holdout` is refused.
- `nb-stage8`: `delivered` requires the latest executor run of the source to have succeeded and to have written the delivered `.ipynb`.

## How to get to it (user POV)

Stage 8, or "make a notebook that reproduces this".

## Driving it with verify-vibe-data-sci

- **Live.** In a project made by init, `live.py` with "Run exactly `<py> <plugin>/scripts/run.py --flow a1 notebooks/x.py`". The run dir's `notebook.json` shows `"ok": true`.
- **Evals.** `notebook_reruns` re-runs every delivered notebook after the agent finishes.

## Gotchas

- A Jupyter kernel cannot start when the Claude Code sandbox is on (TCP and Unix socket binds are denied); that is why the runner uses IPython directly (DECISIONS 89, 108).
