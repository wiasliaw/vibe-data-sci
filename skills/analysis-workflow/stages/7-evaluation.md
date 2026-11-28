# Stage 7: Evaluation and interpretation

**Input**: the best model, the experiment records. **Output**: test set results, evaluation report, evaluation review. **Review point**: yes.

## Steps

1. Evaluate once:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/scripts/evaluate_holdout.py --flow <flow>
   ```

   It computes the main metric of the task brief and the `additional_metrics`: in the operating system sandbox (`sandbox-exec`), it first does a dry run of `src/predict.py` on the development set, reads the test set only when the dry run passes, and then writes `logs/holdout_access.jsonl` and `reports/<flow>/test_metrics.json`. A second call is always refused. When the dry run fails, the test set was not used; fix `src/predict.py` and call it again. The pure analysis route has no test set and skips this step. Exception: a pure analysis child flow picked in entry B (DECISIONS 134). The same command does a dry run of `src/analyze.py` on the development set in the sandbox, then runs it once on the confirmation set, and decides whether the finding is confirmed from the `estimate`, `direction` and `success_threshold` of the task brief; the output lists the estimates of both the development set and the confirmation set.
2. Write `reports/<flow>/eval_report.md` (template `templates/eval_report.md`). Copy the test set numbers exactly from the output of `evaluate_holdout.py`, and compare them with the baseline, the cross-validation and the success criterion. When there are both a neural network and a tree model, compare them side by side (SPEC 8).
3. Hand the review to the `eval-reviewer` subagent. It writes `reports/<flow>/eval_review.md`, with one of these three verdicts:
   - `Verdict: pass`
   - `Verdict: fail (report problem)`: change only the report, do not evaluate again, and review again.
   - `Verdict: fail (process problem)`: leakage, a wrong split, a wrong metric. The test set is already used, so **do not go back to stage 6 and evaluate again**. Stop, report the problem and the evidence to the user, and ask the user to choose one of two options: obtain new data; or re-split and mark the test set as contaminated in the report (DECISIONS 36).
4. After the review passes, give the review summary, wait for the user's reply, record the confirmation, `advance`.

When the user points out a process problem at the review point, handle it like the "process problem" in step 3: do not evaluate again; stop and ask the user to decide.

## Check (`evaluated_once_and_reviewed`)

`evaluate_holdout.py` ran successfully exactly once for this flow (zero times for the pure analysis route; exactly once for a pure analysis child flow from entry B too); the evaluation report is complete and states the test set values; the evaluation review verdict is pass, and the review is newer than the report; there is a user confirmation.
