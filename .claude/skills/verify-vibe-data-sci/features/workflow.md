# Analysis workflow, stages 0 to 8

`analysis-workflow` drives one entry A flow from `task_brief.md` to a delivered notebook. Each stage ends with `state.py advance`, which runs that stage's rule in `check_stage.py`.

## Sub-features

- `wf-review-points`: stops at stages 0, 2, 7 with a one-page summary; continues only after the user's reply is cited in `state.py confirm`.
- `wf-routes`: `tabular` and `analysis` in M4; `analysis` skips stages 4 and 6.
- `wf-split`: `split.py` seals `data/holdout/<flow>/test.parquet`; refuses duplicates without `--dedupe` or `--keep-duplicates`.
- `wf-train`: `train.py` rounds through `run.py`, baseline first, fold checkpoints, the run dir's `status.json` stop condition.
- `wf-rules`: `brief_complete`, `route_chosen`, `holdout_sealed`, `pipeline_reviewed`, `modeling_stopped`, `evaluated_once_and_reviewed`, `delivered`.

## How to get to it (user POV)

"Predict X from this file, use the full vibe-data-sci workflow", in a project made by init.

## Driving it with verify-vibe-data-sci

- **Evals.** `run_evals.py --milestone M4`: `m4-tabular-clf`, `m4-tabular-reg`, `m4-analysis`, `m4-process-failure`.
- **By hand, fast.** In a scaffolded scratch project, play the agent: write `task_brief.md` from `templates/task_brief.md`, log prompts by piping `{"prompt","prompt_id","cwd"}` into `hooks/log_prompt.py`, then `snapshot.py` → `profile.py` → `split.py --dedupe` → `src/pipeline.py` and `src/predict.py` → `run.py` with `src/pipeline.py fit`, `smoke_test.py`, `train.py` rounds → `evaluate_holdout.py` → `run.py` with the notebook, calling `state.py advance` after each stage. Every refusal must name what is missing.

## Gotchas

- The user's global rules make the agent question weak success criteria at stage 0; that costs an extra reply and shows as an unplanned intervention.
- `/tmp` is a symlink to `/private/tmp`; scripts must resolve paths before comparing them.
