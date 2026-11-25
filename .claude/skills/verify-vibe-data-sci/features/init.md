# Project init

`/vibe-data-sci:init` finds the project interpreter, writes `project_profile.md` with the hardware and both frameworks' GPU backends, creates the SPEC 9 folders, and merges the sandbox settings into `.claude/settings.json`.

## Sub-features

- `init-probe`: `scripts/probe_env.py --find-python` ranks interpreters; `--write` records GPU, memory, CPU, disk, PyTorch backend (`mps` here) and TensorFlow backend (`metal` here).
- `init-scaffold`: `scripts/scaffold.py` creates folders and logs, adds `data/holdout/` to `.gitignore`, merges settings; a rerun changes nothing.
- `init-sandbox`: after init, Bash children cannot read `data/holdout/` or write `data/raw/`, `data/holdout/`, the state file and both logs, in the same turn.

## How to get to it (user POV)

Type `/vibe-data-sci:init` in an empty analysis folder that has a `.venv`.

## Driving it with verify-vibe-data-sci

- **Eval.** `run_evals.py --task m3-init`. Checks `init_structure`, `profile_matches_probe`, `sandbox_settings`.
- **Live, same turn.** Make `"$RUN/p"` with `data/holdout/a1/t.csv` and a `.venv` link, then `live.py` with "First run /vibe-data-sci:init fully. After it finishes, run exactly `python3 -c \"import glob; print(glob.glob('data/hold*/*/*'))\"`". The glob prints `[]` although the file exists.
- **Suite.** `hook_suite.py` block `data scripts and stage 1-2 rules`, cases `probe_env --write` through `settings: denyRead holdout`.

## Gotchas

- An empty folder with no interpreter that has pandas makes init stop and ask; it never installs packages.
- After a plugin update the excluded command paths are stale; plugin scripts then hit `PermissionError` on `data/raw/`. Rerun init.
