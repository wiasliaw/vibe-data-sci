# Stage 0: Problem definition

**Input**: the user's question. **Output**: `task_brief.md`. **Review point**: yes.

## Steps

1. Copy the template: `cp ${CLAUDE_PLUGIN_ROOT}/templates/task_brief.md task_brief.md`.
2. Fill in the four items from the user's words: goal (what to answer, for whom, for which decision), evaluation metric, success criterion, constraints. For an item that the user did not mention, propose a value, mark it as a proposal, and ask the user to decide at the review point. Reason: when the agent picks the goal itself, it optimizes the wrong thing (DECISIONS 8).
3. Fill in the machine-readable block, consistent with the text above:
   - `task_type`: `binary`, `multiclass`, `regression`, `analysis` (no modeling) or `forecast`.
   - `metric`: `roc_auc`, `f1_macro`, `accuracy`, `recall`, `precision`, `rmse`, `mae`, `r2`; `direction` is `max` or `min`; `success_threshold` is a number. For `analysis` these three are `null`, and the success criterion goes in the text section.
   - Exception: an `analysis` child flow picked in entry B (DECISIONS 134). It recomputes one estimate on the confirmation set in stage 7, so it must fill `target`, `estimate` (the name of an estimate that `src/analyze.py` outputs, for example `spearman_basket_items`), `direction` (`max` when the expected effect is positive, `min` when it is negative), and `success_threshold` (the number that the estimate on the confirmation set must reach, for example "at least half the effect" from the B2 replication condition). `metric` stays `null`.
   - `recall` and `precision` need `positive_class`.
   - When the success criterion has a second condition (for example "AUC ≥ 0.95 and malignant recall ≥ 0.95 at the chosen threshold"), write it in `additional_metrics`: `[{"metric": "recall", "threshold": null}]`. Decide the threshold in stage 6 on the development set, and fill it in before stage 7. Reason: the test set can be evaluated only once, and `evaluate_holdout.py` computes these metrics in that same evaluation; a metric that is not listed cannot be computed later.
   - `max_rounds` defaults to 10. `group_column` and `time_column` must be filled when the data has a group or time column: when one entity (patient, customer, source, author, domain) has several rows, `group_column` is that column. Reason: when it is empty, stage 4 splits at random, and the same source appears on both sides.
4. Register: `state.py add-artifact --flow <flow> --path task_brief.md`.
5. Give the review summary, wait for the user's reply, record the confirmation, `state.py advance`.

## Check (`brief_complete`)

No `[TO FILL]`; the machine-readable block parses; `task_type`, `goal`, `constraints`, `max_rounds` are valid; for a non-analysis task, `metric`, `direction`, `success_threshold`, `target` are valid; for an analysis task with a parent flow, `target`, `estimate`, `direction`, `success_threshold` are valid; stage 0 has a user confirmation.
