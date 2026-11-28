---
name: notebook
description: Write and run Jupyter notebooks for a vibe-data-sci project - edit them as jupytext percent-format .py files, run them from a fresh interpreter top to bottom, and fix the first failing cell. Use for stage 8 delivery, and whenever the user wants a notebook that reproduces an analysis.
---

# Notebook

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

## Structure rules

- Edit as `.py` (jupytext percent format: `# %%` separates cells, `# %% [markdown]` marks a text cell); do not edit the JSON of `.ipynb` directly. Reason: JSON breaks easily, and its diffs are hard to review.
- File names follow the stage or the flow: `notebooks/<flow>_delivery.py` for delivery, `notebooks/<stage>_<topic>.py` for exploration.
- The first cell holds the imports and the seeds; data paths are relative to the project root.
- `holdout` must not appear, and do not read `data/holdout/`. Read the test set results from `reports/<flow>/test_metrics.json`. Reason: a notebook rerun must not use the test set again.
- Do not put long training in a notebook; load the model from `checkpoints/` instead.
- When a notebook runs, it can write only the run folder of that run (`os.environ["VDS_RUN_DIR"]`) and the temporary folder; in stages 7 and 8 it cannot write `checkpoints/`. To rerun the pipeline, point `--state-dir` and the outputs to the temporary folder.

## Running

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> notebooks/<name>.py
```

In its sandbox, the executor uses `run_notebook.py` to convert the `.py` to `.ipynb`, runs it in a fresh interpreter from the first cell in order, saves the outputs, and writes `notebook.json` to the run folder of that run (DECISIONS 141, 142). `run_notebook.py` cannot run directly. On failure, report the cell number, its first lines, the error name and the message. Change the `.py` and run again until it succeeds.

The execution engine is IPython's `InteractiveShell`, not a Jupyter kernel. Reason: when the Claude Code sandbox is on, it forbids the local ports and Unix sockets that a kernel needs (DECISIONS 89, 108). Magic commands, `display()`, tables and matplotlib figures work; features that only a Jupyter kernel has (interactive widgets) are not supported.

Always run the notebook once from the top before delivery, because leftover kernel state can make a notebook look runnable when it cannot actually be reproduced.
