# Tabular data: baselines, linear models, tree models

## Each round

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train.py --round <N> --model <model> [--params '<JSON>'] --change "<what this round changed>"
```

| `--model` | Classification | Regression | Notes |
|---|---|---|---|
| `dummy` | prior distribution | mean | the baseline for round 1 |
| `logreg` | yes | no | logistic regression after standardization, one of the baselines |
| `ridge`, `linear` | no | yes | linear model after standardization, one of the baselines |
| `hgb` | yes | yes | `HistGradientBoosting`, the main model for tabular data; handles missing values natively |
| `rf` | yes | yes | random forest |

- Cross-validation: stratified K-fold for classification, K-fold for regression; when the split is by group, `GroupKFold` (the number of feature rows must equal the number of development set rows). `--folds` defaults to 5.
- Common single changes: for `hgb`, `{"learning_rate": 0.05, "max_iter": 400}`, `{"max_leaf_nodes": 63}`, `{"l2_regularization": 1.0}`; add or remove a group of features (back to stage 5); with class imbalance, `{"class_weight": "balanced"}`.
- When a run takes more than a few minutes, run it with background Bash and read `progress.md` in the run folder of that run.

## GPU

scikit-learn tree models use only the CPU. GPU training for XGBoost and LightGBM needs CUDA and does not work on Apple Silicon (SPEC 11); the first version of `train.py` does not support them.

## Reading the result

`train.py` returns the cross-validation result of the round and `status`. When `status.stop` is not `null`, stop modeling and go to stage 7. `best_round` is the round with the best cross-validation score; stage 7 evaluates it.
