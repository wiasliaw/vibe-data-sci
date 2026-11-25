# 階段 3：分流

**輸入**：任務說明、資料概況。**產出**：狀態檔中的路徑。**審核點**：否。

## 五條路徑

| 路徑 | 何時用 | 之後讀 |
|---|---|---|
| `analysis` | `task_type` 為 `analysis`：計算與比較，不建模 | 跳過階段 4、6；階段 5 做清洗與計算 |
| `tabular` | 表格資料的分類或迴歸 | model-training 的 `tabular.md`；神經網路另讀 `neural.md` |
| `timeseries` | `task_type` 為 `forecast` | model-training 的 `timeseries.md` |
| `image` | 輸入是影像，限微調預訓練模型 | model-training 的 `vision.md` |
| `text` | 輸入是長文字，限微調預訓練模型 | model-training 的 `text.md` |

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py set-route --flow <流程> --route <路徑>
```

影像與文字只做預訓練模型的微調，不從零設計架構（DECISIONS 7）。

## 檢查（`route_chosen`）

路徑是五者之一，且符合 `task_type`：`analysis` 只能走 `analysis`；`forecast` 只能走 `timeseries`；分類與迴歸走 `tabular`、`image` 或 `text`。
