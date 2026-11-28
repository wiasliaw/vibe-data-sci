---
name: data-profiling
description: Profile a tabular dataset and write the profile report with its suspicion list - column types, missing values, distributions, outliers, duplicates, format inconsistencies, numbers stored as text, the relation of each column to the target, and possible leaks. Use at stage 2 of the analysis workflow, or on its own whenever the user asks what is in a dataset or whether it is clean.
---

# Data profile

Produces two files, `reports/profile_<name>.md` (the report and the suspicion list) and `reports/profile_<name>.json` (all the numbers). It can be used on its own, without the full flow. For image and text data, also run `profile_media.py --kind image|text`, which writes `reports/profile_<name>_media.md` with suspicion ids from M01; data-profiler merges it into the suspicion list of the profile report.

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

## Steps

1. The data must first be a snapshot (data-access skill). Read only the snapshots in `data/raw/`; do not read `data/holdout/`.
2. Hand the work to the `data-profiler` subagent, and tell it the flow id (if any), the snapshot path, the target column (if any), and the data background the user described. Reason: the profile output is long, so the subagent writes the details to files and the main conversation gets only the summary (SPEC 7.3).
3. The subagent runs:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-profiling/scripts/profile.py --input data/raw/<name>.parquet --target <target column> --project .
   ```

   Then it fills in every section of the report marked `[TO FILL]`: what each row represents, what each column means, and the points the user must confirm. It can add suspicions (ids from A01); it cannot delete the suspicions that `profile.py` found.
4. When in a flow, register the output (stage 2):

   ```sh
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <flow> --path reports/profile_<name>.md
   ```

5. Report to the user: with the subagent's summary, list the suspicions and the suggested handling, and ask the user to decide.

## Stage 2 check

At stage 2, `check_stage.py` requires: each snapshot has a report; no `[TO FILL]` is left in the report; each suspicion id in `profile_<name>.json` appears in the suspicion list of the report. Reason: problems the program found must not disappear while the report is written; the user decides how to handle them at the review point.

## Reading notes

- `possible_leak`: one column alone predicts the target almost perfectly. First ask whether it is known at prediction time; columns whose names look like an outcome, an approval, or a status after the fact are usually leakage. When a result is unreasonably good, suspect leakage before you report it (SPEC 8).
- `duplicate_rows`: decide whether to deduplicate before the stage 4 split; otherwise the same record goes into both the training set and the test set.
- `id_like`: do not use an identifier as a feature; when one entity has several rows, split by group.
- When the statistics come from a sample, the Source section of the report says so; when the sampling fraction is low, rare categories and extreme values can be missed.
