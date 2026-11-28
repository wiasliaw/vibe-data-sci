# 時間序列預測

`task_type` 為 `forecast`，路徑 `timeseries`。任務說明要有 `time_column`、目標欄位、預測範圍（幾步）。

## 階段 4：依時間切分

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split_time.py --flow <流程> --snapshot data/raw/<名稱>.parquet --time-col <時間欄> --test-periods <預測範圍>
```

測試集是最後 `--test-periods` 個時間點，開發集全部早於它。理由：隨機切分會讓模型看到測試期之後的資料，分數失真（SPEC 11）。測試期的長度設成要預測的範圍，評估才對應真實用法：從開發集最後一天往後預測整段。

## 階段 5：不使用未來資訊的特徵

在 `src/pipeline.py` 中用 `lag_features.make_features`（`sys.path.insert(0, "${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts")` 後匯入）：

- 每個滯後與滾動視窗至少往前 `horizon` 步，`make_features` 會拒絕較短的滯後。理由：預測第 h 步時，最近的已知值是 h 步之前。
- 日曆特徵（月、週、星期）可以用，它們在預測當下就已知。
- 缺值：依階段 2 的決定處理（例如線性內插），只能用過去的值；寫進清洗紀錄。
- `src/predict.py` 收到的是測試期的時間列（沒有目標值），要從開發集（`data/interim/<流程>/train.parquet`）接上歷史再算特徵。

## 階段 6：回測與簡單基準

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 1 --model seasonal_naive --season <季節長度> --horizon <預測範圍> --change "季節性基準"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 2 --model naive --horizon <預測範圍> --change "上期值基準"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/backtest.py --round 3 --model hgb --horizon <預測範圍> --change "..."
```

- 第 1 輪必須是 `naive` 或 `seasonal_naive`；兩個都要跑，報告必須同時列出兩者與模型的結果（SPEC 8）。理由：時間序列的模型常常贏不了「和去年同期一樣」。
- 回測：在開發集內取 `--folds` 個切點，每個切點只用之前的資料，預測接下來 `--horizon` 步。`--window rolling --train-size N` 只用最近 N 列。存下的模型用同一種視窗擬合：expanding 用全部開發集，rolling 用開發集最後 N 列，所以回測分數對應的就是存下的模型（DECISIONS 164）。
- 指標用 `mae` 或 `rmse`。

## 評估

`evaluate_holdout.py` 把測試期的時間列交給 `src/predict.py`，比較整段預測與實際值。報告寫明預測範圍、基準的分數，以及誤差是否隨步數增加。
