# 階段 5：清洗與特徵

**輸入**：開發集、資料概況、使用者在階段 2 的決定。**產出**：`src/pipeline.py`、`src/predict.py`、清洗紀錄、特徵清單、洩漏審查。**審核點**：否。

## 管線的介面

`smoke_test.py`、`train.py`、`evaluate_holdout.py` 依這個介面呼叫，名稱與參數不能改。你自己執行時一律經由執行器（主技能「執行程式」）：

```
<py> src/pipeline.py fit --input <原始格式的 parquet> --out <特徵 parquet> --state-dir <資料夾>
<py> src/pipeline.py transform --input <沒有目標欄位的原始 parquet> --out <特徵 parquet> --state-dir <資料夾>
<py> src/predict.py --input <沒有目標欄位的原始 parquet> --output <預測 parquet> --model <model.joblib> --state-dir <資料夾>
```

- `fit` 只用輸入的列擬合參數（補值的中位數、類別清單、標準化參數），存進 `--state-dir`；輸出全為數值的特徵加上目標欄位。
- `transform` 與 `predict` 讀 `--state-dir` 的參數，不重新擬合。
- `predict` 輸出一列對應一列輸入：`prediction` 欄；指標是 `roc_auc` 時，每個類別一個 `proba_<類別>` 欄。模型檔是 `train.py` 寫的 `joblib`，內容為 `{"model", "features", "target", "task_type"}`。
- `src/` 不得出現 `holdout`。`predict.py` 在階段 7 會在一個不能讀測試集、不能寫專案、沒有網路的作業系統沙盒（macOS `sandbox-exec`）中執行，與 Claude Code 沙盒無關。

## 做法

1. 依使用者在階段 2 的決定寫清洗規則，每條規則與理由記在 `reports/<流程>/cleaning_log.md`。
2. 寫 `src/pipeline.py` 與 `src/predict.py`。每個特徵檢查是否用到未來資訊或目標欄位。
3. 在開發集上擬合：`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> src/pipeline.py fit --input data/interim/<流程>/train.parquet --out {run_dir}/features.parquet --state-dir checkpoints/<流程>/pipeline`。訓練腳本預設讀最近一次成功執行輸出的 `features.parquet`；管線的參數存在 `checkpoints/<流程>/pipeline`，`evaluate_holdout.py` 會檢查它們是成功執行寫出的檔案（DECISIONS 142）。
4. 小樣本跑通：`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/smoke_test.py`。失敗就修，不能跳過。
5. 寫 `reports/<流程>/feature_list.md`（範本 `templates/feature_list.md`）。
6. 把洩漏審查交給 `leakage-reviewer` 子代理，告訴它流程編號。它寫 `reports/<流程>/leakage_review.md`，第一行結論是「結論：通過」或「結論：不通過」。不通過就照它的理由修改，重跑第 3、4 步，再審一次。理由：由沒看過製作過程的代理來審，才抓得到自己看不見的洩漏。
7. 登記產出並 `advance`。

純分析路徑：管線只需要 `fit`；沒有階段 4 的流程沒有 `data/interim/<流程>/train.parquet`，開發資料就是階段 1 登記的快照 `data/raw/<名稱>.parquet`，smoke test 也從它取樣（DECISIONS 148）；計算與比較寫成 `src/` 的程式並經由執行器執行，結果寫在 `reports/<流程>/analysis.md`（含估計值、信賴區間與產生它的 `run_id`），不需要 `predict.py`、特徵清單與洩漏審查。

入口 B 挑出的純分析子流程另寫 `src/analyze.py`（DECISIONS 134）。`evaluate_holdout.py` 在階段 7 用它在確認集上重算同一個估計值，所以 `analysis.md` 的數字也必須由它算出：

```
<py> src/analyze.py --input <含目標欄位的原始 parquet> --output <json>
```

- 輸出 `{"estimates": {"<名稱>": {"value": 數字, "ci_low": 數字或 null, "ci_high": 數字或 null, "n": 列數}}}`。任務說明的 `estimate` 必須是其中一個名稱。
- 自己做清洗（可以呼叫 `src/pipeline.py` 的函式），不讀其他檔案，不寫檔案到 `--output` 以外的地方。理由：它在不能寫專案、沒有網路的沙盒中執行。
- 隨機性（例如 bootstrap 信賴區間）用固定種子。
- 先在開發集上執行：`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> src/analyze.py --input data/interim/<流程>/train.parquet --output {run_dir}/development_estimates.json`，把結果與 `run_id` 寫進 `analysis.md`。

## 檢查（`pipeline_reviewed`）

`src/pipeline.py` 存在；入口 B 的純分析子流程有 `src/analyze.py`；純分析路徑至少有一次成功執行 `src/` 的檔案；`src/`、`notebooks/` 沒有 `holdout`；該流程最近一次經由執行器的 smoke test 通過且 `src/` 之後沒改；清洗紀錄非空；特徵清單完整；洩漏審查結論為通過，且晚於 `src/` 與特徵清單的最後修改。
