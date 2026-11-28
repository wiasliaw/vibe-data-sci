# Stage 4: Validation design

**Input**: snapshots, task brief, data profile. **Output**: the sealed test set, the development set, the split record. **Review point**: no.

Decide how to validate and seal the test set first, before you touch features (DECISIONS 9).

## Choosing the split method

- Classification: `stratified` (default).
- Regression: `random`.
- One entity has several rows (patient, customer, source): `group`, with `--group-col` naming the group column. Rows of one group must not cross the split.
- Time series: `split_time.py` (M6).
- A flow from exploration mode: `--from-parent`, which uses the confirmation set of the parent flow as the test set and does not re-split. A pure analysis child flow is split too (DECISIONS 134), because it confirms the finding on the confirmation set in stage 7.

## Steps

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split.py --flow <flow> --snapshot data/raw/<name>.parquet [--method group --group-col <column>] [--dedupe]
```

- When the data has fully duplicate rows, `split.py` refuses to split unless you pass `--dedupe` (deduplicate first) or `--keep-duplicates` (and write the reason in the task brief). Reason: duplicate rows across the split are leakage. Choose according to the user's decision in stage 2.
- The test set can be split only once. When the split is wrong, do not re-split; stop and ask the user.

Outputs: `data/holdout/<flow>/test.parquet` (sealed), `data/interim/<flow>/train.parquet` (development set), `experiments/<flow>/split.json`. From then on, all work uses only the development set; cross-validation happens inside the development set.

## Check (`holdout_sealed`)

The split record exists; the sealed test set exists; the sha256 of the development set matches the record; for a group split, no group is on both sides.
