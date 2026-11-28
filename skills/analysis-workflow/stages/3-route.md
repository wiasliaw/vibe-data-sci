# Stage 3: Routing

**Input**: task brief, data profile. **Output**: the route in the state file. **Review point**: no.

## Five routes

| Route | When to use | Read next |
|---|---|---|
| `analysis` | `task_type` is `analysis`: computation and comparison, no modeling | Skip stages 4 and 6; stage 5 does the cleaning and computation. A child flow from entry B skips only stage 6 |
| `tabular` | Classification or regression on tabular data | `tabular.md` of model-training; for neural networks, also `neural.md` |
| `timeseries` | `task_type` is `forecast` | `timeseries.md` of model-training |
| `image` | The input is images; fine-tuning of a pretrained model only | `vision.md` of model-training |
| `text` | The input is long text; fine-tuning of a pretrained model only | `text.md` of model-training |

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py set-route --flow <flow> --route <route>
```

For images and text, only fine-tune a pretrained model; do not design an architecture from scratch (DECISIONS 7).

## Differences between routes in stages 4 to 6

| Route | Stage 4 | Stage 5 | Stage 6 |
|---|---|---|---|
| `analysis` | Skipped; a child flow from entry B uses `split.py --from-parent` | Cleaning and computation, results in `analysis.md`; a child flow from entry B also writes `src/analyze.py` | Skipped |
| `tabular` | `split.py` (stratified, random or by group) | Numeric features, leakage review | `train.py`; neural networks: `train_torch.py`, `train_tf.py` |
| `timeseries` | `split_time.py` (test period at the end) | Lags from `lag_features.py` of at least one forecast horizon | `backtest.py`, baselines `naive` and `seasonal_naive` |
| `image` | `split.py --method group` (by source) | Build the file list, keep the path column | `finetune_torch.py` or `finetune_tf.py` |
| `text` | `split.py --method group` (by source) | Prepare the text, keep the text column | `finetune_torch.py` or `finetune_tf.py`, state the truncation length |

When the task brief has `group_column`, stage 4 must split by group; `forecast` must split by time. Round 1 of stage 6: for `tabular`, `image` and `text` it is the `train.py` baseline (`dummy` for images and text); for `timeseries` it is `naive` or `seasonal_naive`.

## Check (`route_chosen`)

The route is one of the five, and matches `task_type`: `analysis` can take only `analysis`; `forecast` can take only `timeseries`; classification and regression take `tabular`, `image` or `text`.
