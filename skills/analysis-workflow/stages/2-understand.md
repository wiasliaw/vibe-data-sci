# Stage 2: Data understanding

**Input**: snapshots. **Output**: `reports/profile_<name>.md` and `.json` for each snapshot. **Review point**: yes.

## Steps

1. Follow the data-profiling skill: hand each snapshot and the flow id to the `data-profiler` subagent. It runs `profile.py` and fills in every `[TO FILL]`.
2. Register each report: `state.py add-artifact --flow <flow> --path reports/profile_<name>.md`.
3. The review summary lists the suspicions and the proposed handling, in particular:
   - Whether to drop fully duplicate rows (this decides `--dedupe` of `split.py`).
   - Whether each `possible_leak` column is known at prediction time.
   - ID or group columns (this decides whether to split by group).
4. Write the user's decisions into the constraints section of `task_brief.md` (for example "drop duplicate rows", "exclude column X"), and record them with `state.py note`.

## Check (`profile_report_complete`)

Every snapshot has a report; no `[TO FILL]`; every suspicion id that `profile.py` found is in the suspicion list; stage 2 has a user confirmation.
