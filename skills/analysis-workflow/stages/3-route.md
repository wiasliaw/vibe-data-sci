# 階段 3：分流

**輸入**：任務說明、資料概況。**產出**：狀態檔中的路徑。**審核點**：否。

## 五條路徑

| 路徑 | 何時用 | 之後讀 |
|---|---|---|
| `analysis` | `task_type` 為 `analysis`：計算與比較，不建模 | 跳過階段 4、6；階段 5 做清洗與計算。入口 B 的子流程只跳過階段 6 |
| `tabular` | 表格資料的分類或迴歸 | model-training 的 `tabular.md`；神經網路另讀 `neural.md` |
| `timeseries` | `task_type` 為 `forecast` | model-training 的 `timeseries.md` |
| `image` | 輸入是影像，限微調預訓練模型 | model-training 的 `vision.md` |
| `text` | 輸入是長文字，限微調預訓練模型 | model-training 的 `text.md` |

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py set-route --flow <流程> --route <路徑>
```

影像與文字只做預訓練模型的微調，不從零設計架構（DECISIONS 7）。

## 各路徑在階段 4 到 6 的差異

| 路徑 | 階段 4 | 階段 5 | 階段 6 |
|---|---|---|---|
| `analysis` | 跳過；入口 B 的子流程用 `split.py --from-parent` | 清洗與計算，結果寫 `analysis.md`；入口 B 的子流程另寫 `src/analyze.py` | 跳過 |
| `tabular` | `split.py`（分層、隨機或依群組） | 數值特徵、洩漏審查 | `train.py`；神經網路 `train_torch.py`、`train_tf.py` |
| `timeseries` | `split_time.py`（測試期在最後） | `lag_features.py` 的滯後至少一個預測範圍 | `backtest.py`，基準 `naive` 與 `seasonal_naive` |
| `image` | `split.py --method group`（依來源） | 整理清單，保留路徑欄 | `finetune_torch.py` 或 `finetune_tf.py` |
| `text` | `split.py --method group`（依來源） | 整理文字，保留文字欄 | `finetune_torch.py` 或 `finetune_tf.py`，寫明截斷長度 |

任務說明有 `group_column` 時，階段 4 必須依群組切分；`forecast` 必須依時間切分。階段 6 的第 1 輪：`tabular`、`image`、`text` 是 `train.py` 的基準（影像與文字用 `dummy`）；`timeseries` 是 `naive` 或 `seasonal_naive`。

## 檢查（`route_chosen`）

路徑是五者之一，且符合 `task_type`：`analysis` 只能走 `analysis`；`forecast` 只能走 `timeseries`；分類與迴歸走 `tabular`、`image` 或 `text`。
