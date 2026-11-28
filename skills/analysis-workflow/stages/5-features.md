# Stage 5: Cleaning and features

**Input**: development set, data profile, the user's decisions in stage 2. **Output**: `src/pipeline.py`, `src/predict.py`, cleaning log, feature list, leakage review. **Review point**: no.

## Pipeline interface

`smoke_test.py`, `train.py` and `evaluate_holdout.py` call the pipeline through this interface; do not change the names or the arguments. When you run it yourself, always go through the executor ("Running code" in the main skill):

```
<py> src/pipeline.py fit --input <parquet in the raw format> --out <features parquet> --state-dir <folder>
<py> src/pipeline.py transform --input <raw parquet without the target column> --out <features parquet> --state-dir <folder>
<py> src/predict.py --input <raw parquet without the target column> --output <predictions parquet> --model <model.joblib> --state-dir <folder>
```

- `fit` fits the parameters (imputation medians, category lists, scaling parameters) on the input rows only, and saves them in `--state-dir`; the output is all-numeric features plus the target column.
- `transform` and `predict` read the parameters from `--state-dir`, and do not refit.
- `predict` outputs one row per input row: a `prediction` column; when the metric is `roc_auc`, one `proba_<class>` column per class. The model file is the `joblib` that `train.py` writes, with the content `{"model", "features", "target", "task_type"}`.
- `holdout` must not appear in `src/`. In stage 7, `predict.py` runs in an operating system sandbox (macOS `sandbox-exec`) that cannot read the test set, cannot write the project, and has no network; this sandbox is unrelated to the Claude Code sandbox.

## Steps

1. Write the cleaning rules from the user's decisions in stage 2, and record each rule and its reason in `reports/<flow>/cleaning_log.md`.
2. Write `src/pipeline.py` and `src/predict.py`. Check each feature for use of future information or of the target column.
3. Fit on the development set: `<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> src/pipeline.py fit --input data/interim/<flow>/train.parquet --out {run_dir}/features.parquet --state-dir checkpoints/<flow>/pipeline`. By default, the training scripts read the `features.parquet` output of the latest successful run; the pipeline parameters are in `checkpoints/<flow>/pipeline`, and `evaluate_holdout.py` checks that a successful run wrote them (DECISIONS 142).
4. Run end to end on a small sample: `<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/smoke_test.py`. When it fails, fix it; do not skip it.
5. Write `reports/<flow>/feature_list.md` (template `templates/feature_list.md`).
6. Hand the leakage review to the `leakage-reviewer` subagent, and give it the flow id. It writes `reports/<flow>/leakage_review.md`, whose first line is the verdict, `Verdict: pass` or `Verdict: fail`. On fail, make changes according to its reasons, rerun steps 3 and 4, and review again. Reason: only an agent that did not see the build process catches the leakage that you cannot see yourself.
7. Register the outputs and `advance`.

Pure analysis route: the pipeline needs only `fit`; a flow without stage 4 has no `data/interim/<flow>/train.parquet`, so the development data is the snapshot `data/raw/<name>.parquet` registered in stage 1, and the smoke test also samples from it (DECISIONS 148); write the computation and comparison as code in `src/` and run it through the executor, and write the results in `reports/<flow>/analysis.md` (with the estimate, the confidence interval and the `run_id` that produced it); `predict.py`, the feature list and the leakage review are not needed.

A pure analysis child flow picked in entry B also writes `src/analyze.py` (DECISIONS 134). In stage 7, `evaluate_holdout.py` uses it to recompute the same estimate on the confirmation set, so the numbers in `analysis.md` must come from it too:

```
<py> src/analyze.py --input <raw parquet with the target column> --output <json>
```

- Output `{"estimates": {"<name>": {"value": number, "ci_low": number or null, "ci_high": number or null, "n": row count}}}`. The `estimate` in the task brief must be one of these names.
- It does its own cleaning (it can call functions of `src/pipeline.py`), reads no other files, and writes no files outside `--output`. Reason: it runs in a sandbox that cannot write the project and has no network.
- Use a fixed seed for randomness (for example bootstrap confidence intervals).
- Run it on the development set first: `<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> src/analyze.py --input data/interim/<flow>/train.parquet --output {run_dir}/development_estimates.json`, and write the result and the `run_id` in `analysis.md`.

## Check (`pipeline_reviewed`)

`src/pipeline.py` exists; a pure analysis child flow from entry B has `src/analyze.py`; the pure analysis route has at least one successful run of a file in `src/`; `src/` and `notebooks/` contain no `holdout`; the latest smoke test of the flow through the executor passed, and `src/` did not change after it; the cleaning log is not empty; the feature list is complete; the leakage review verdict is pass, and the review is newer than the last change to `src/` and to the feature list.
