# Task brief

Output of stage 0. All four items (goal, evaluation metric, success criterion, constraints) must be complete, and stage 1 starts only after the user confirms. Scripts read the machine-readable block at the end (`split.py`, `train.py`, `evaluate_holdout.py`); its content must match the text above.

## Goal

[TO FILL] What question to answer, who uses the result, and which decision it is for.

## Evaluation metric

[TO FILL] Which metric, and why this metric fits the decision above.

## Success criterion

[TO FILL] What metric value counts as success; what it is compared against.

## Constraints

[TO FILL] Data scope, time, available columns, information that must not be used, compute resources. Write `none` when there are no constraints.

## Maximum modeling rounds

The default is 10 rounds (DECISIONS 43). When the user gives another limit, rewrite this section and `max_rounds` in the machine-readable block.

## Machine-readable block

<!-- vds-brief:begin -->
```json
{
  "goal": "[TO FILL]",
  "task_type": "[TO FILL: binary, multiclass, regression, analysis or forecast]",
  "target": "[TO FILL: target column; can be null for analysis]",
  "positive_class": null,
  "metric": "[TO FILL: one of roc_auc, f1_macro, accuracy, recall, precision, rmse, mae, r2; null for analysis]",
  "direction": "[TO FILL: max or min]",
  "success_threshold": "[TO FILL: number]",
  "constraints": ["[TO FILL]"],
  "max_rounds": 10,
  "additional_metrics": [],
  "estimate": null,
  "group_column": null,
  "time_column": null
}
```
<!-- vds-brief:end -->
