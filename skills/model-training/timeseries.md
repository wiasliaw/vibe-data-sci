# Time series forecasting

`task_type` is `forecast`, route `timeseries`. The task brief must have `time_column`, the target column and the forecast horizon (number of steps).

## Stage 4: split by time

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split_time.py --flow <flow> --snapshot data/raw/<name>.parquet --time-col <time column> --test-periods <horizon>
```

The test set is the last `--test-periods` time points, and the development set is entirely earlier than it. Reason: a random split lets the model see data from after the test period, and the score is distorted (SPEC 11). Set the length of the test period to the horizon you must forecast, so the evaluation matches real use: forecast the whole span forward from the last day of the development set.

## Stage 5: features that use no future information

In `src/pipeline.py`, use `lag_features.make_features` (import it after `sys.path.insert(0, "${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts")`):

- Every lag and rolling window reaches back at least `horizon` steps; `make_features` refuses shorter lags. Reason: when you forecast step h, the most recent known value is h steps earlier.
- Calendar features (month, week, weekday) are allowed, because they are already known at forecast time.
- Missing values: handle them per the stage 2 decision (for example linear interpolation), with past values only; write it in the cleaning log.
- `src/predict.py` receives the time rows of the test period (with no target values); it must prepend the history from the development set (`data/interim/<flow>/train.parquet`) and then compute the features.

## Stage 6: backtest and simple baselines

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 1 --model seasonal_naive --season <season length> --horizon <horizon> --change "seasonal baseline"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 2 --model naive --horizon <horizon> --change "last period value baseline"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 3 --model hgb --horizon <horizon> --change "..."
```

- Round 1 must be `naive` or `seasonal_naive`; run both, and the report must list both of them together with the model results (SPEC 8). Reason: time series models often fail to beat "the same as the same period last year".
- Backtest: take `--folds` cut points inside the development set; at each cut point, use only the data before it and forecast the next `--horizon` steps. `--window rolling --train-size N` uses only the latest N rows. The saved model is fit with the same kind of window: expanding uses the whole development set, rolling uses the last N rows of the development set, so the backtest score is the score of the saved model (DECISIONS 164).
- Use `mae` or `rmse` as the metric.

## Evaluation

`evaluate_holdout.py` gives the time rows of the test period to `src/predict.py` and compares the whole forecast with the actual values. The report states the horizon, the scores of the baselines, and whether the error grows with the step number.
