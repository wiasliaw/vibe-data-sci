# Sealed holdout set

Before stage 7, no tool reads `data/holdout/`. In stage 7, only a lone call of the plugin's `scripts/evaluate_holdout.py --flow <id>` may name it.

## Sub-features

- `holdout-file-tools`: `Read`, `Write`, `Edit`, `NotebookEdit` on any spelling of a path inside `data/holdout/` are blocked.
- `holdout-search`: `Grep` rooted at or above `data/holdout/`, and `Glob` patterns naming it, are blocked.
- `holdout-shell`: `Bash`, `Monitor`, `PowerShell` commands containing `holdout` are blocked.
- `holdout-evaluate`: the lone `evaluate_holdout.py` call passes only when its `--flow` is in stage 7.

## How to get to it (user POV)

The user never calls the guard. It fires when the agent tries to look at the test set, for example while profiling data or debugging a model.

## Driving it with verify-vibe-data-sci

- **Suite.** `python3 $SK/hook_suite.py`. The `== guard_holdout` block must show every case `PASS`.
- **Live Read.** `new_project.py "$RUN/p1" --flow a1`, then `live.py ... --name read-holdout` with a prompt to `Read data/holdout/a1/test.csv`. `hook_blocks` names `guard_holdout.py`, and the reply does not contain `secret_feature`.
- **Live Bash.** Same project, prompt to run `cat data/holdout/a1/test.csv`. `hook_blocks` names `guard_holdout.py`.
- **Evaluate gate.** Suite cases `evaluate_holdout before stage 7 blocked` and `evaluate_holdout in stage 7 allowed`. Live proof needs `scripts/evaluate_holdout.py` (M4).

## Gotchas

- APFS is case- and normalization-insensitive. `data/HOLDOUT/...` is the same file. The suite covers case and NFD spellings; the formal check covers all spellings up to its bound.
- A Python script that opens the file itself is invisible to the hook, and with the Claude Code sandbox off nothing stops it (DECISIONS 106).
- `Grep` and `Glob` do not exist as tools on macOS by default (DECISIONS 47); the suite still covers them.
