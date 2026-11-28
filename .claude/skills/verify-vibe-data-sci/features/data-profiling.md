# Data profiling

`profile.py` drafts `reports/profile_<name>.md` and `.json`; the `data-profiler` subagent fills every `[TO FILL]`. Stage 2 passes only when nothing is left to fill and no suspicion id was dropped.

## Sub-features

- `profile-suspicions`: duplicates, missing, extreme outliers (beyond 10 IQR), long tails, numbers as text, dates as text, format variants, id-like columns, class imbalance, possible leaks.
- `profile-report`: the report from `templates/profile_report.md`.
- `profile-stage2-rule`: `check_stage.py` rule `profile_report_complete`.

## How to get to it (user POV)

"Profile this data" or "is this data clean", or stage 2 of the workflow.

## Driving it with verify-vibe-data-sci

- **Eval.** `run_evals.py --task m3-csv-dirty`: `suspicions_cover_truth` compares the suspicion list with `truth.json`.
- **Suite.** Cases `profile.py` through `stage 2 rules pass on a complete report`.

## Gotchas

- Genuinely strong features (breast cancer `worst_*`, AUC about 0.97) are flagged `possible_leak`; the profiler must explain, not delete, them.
