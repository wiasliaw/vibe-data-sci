# 表格資料：基準、線性模型、樹模型

## 每一輪

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train.py --round <N> --model <模型> [--params '<JSON>'] --change "<這輪改了什麼>"
```

| `--model` | 分類 | 迴歸 | 說明 |
|---|---|---|---|
| `dummy` | 先驗分布 | 平均值 | 第 1 輪的基準 |
| `logreg` | 是 | 否 | 標準化後的邏輯斯迴歸，基準之一 |
| `ridge`、`linear` | 否 | 是 | 標準化後的線性模型，基準之一 |
| `hgb` | 是 | 是 | `HistGradientBoosting`，表格資料的主力；原生處理缺失值 |
| `rf` | 是 | 是 | 隨機森林 |

- 交叉驗證：分類用分層 K 折，迴歸用 K 折；切分是依群組時用 `GroupKFold`（特徵的列數必須等於開發集的列數）。`--folds` 預設 5。
- 常見的單一改變：`hgb` 的 `{"learning_rate": 0.05, "max_iter": 400}`、`{"max_leaf_nodes": 63}`、`{"l2_regularization": 1.0}`；加或移除一組特徵（回到階段 5）；類別不平衡時 `{"class_weight": "balanced"}`。
- 執行時間超過幾分鐘時，用背景 Bash 執行，讀該次執行輸出資料夾的 `progress.md`。

## GPU

scikit-learn 的樹模型只用 CPU。XGBoost 與 LightGBM 的 GPU 訓練需要 CUDA，在 Apple Silicon 上無法使用（SPEC 11）；第一版的 `train.py` 不支援它們。

## 讀結果

`train.py` 回傳該輪的交叉驗證結果與 `status`。`status.stop` 不是 `null` 時停止建模，進入階段 7。`best_round` 是交叉驗證最好的一輪，階段 7 評估它。
