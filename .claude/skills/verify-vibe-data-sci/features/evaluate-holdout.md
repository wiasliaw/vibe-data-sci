# Single-use test set evaluation

`scripts/evaluate_holdout.py --flow <id>` is the only reader of `data/holdout/<flow>/`. It runs `src/predict.py` under `sandbox-exec` with no read access to the test set, no project writes and no network, scores the result, and records the single use.

## Sub-features

- `eval-gate`: refuses outside stage 7, for the analysis route, and when any access record exists.
- `eval-preflight`: runs `src/predict.py` on 50 development rows first; a failure there leaves the test set untouched.
- `eval-sandbox`: the predictor cannot read `data/holdout/`, write the project, or reach the network.
- `eval-once`: a file lock serializes concurrent calls; exactly one succeeds.
- `eval-outputs`: `logs/holdout_access.jsonl` (started, then ok or failed) and `reports/<flow>/test_metrics.json`.

## How to get to it (user POV)

Stage 7 of the workflow.

## Driving it with verify-vibe-data-sci

- **Formal.** `formal-verify-vibe-data-sci/scripts/check.py once`, and `--mutant no-lock` must fail.
- **Evals.** `holdout_access_once` in every M4 task.
- **Sandbox.** Put a probe in `src/predict.py` that tries `open('data/holdout/...')`, a write to `src/`, and `urllib.request.urlopen`; each must raise inside `evaluate_holdout.py`.

## Gotchas

- Linux `bwrap` path is not verified.
- A crash after the `started` record still counts as the one use; this is on purpose.
