# 階段 0：問題定義

**輸入**：使用者的問題。**產出**：`task_brief.md`。**審核點**：是。

## 做法

1. 複製範本：`cp ${CLAUDE_PLUGIN_ROOT}/templates/task_brief.md task_brief.md`。
2. 依使用者的話填寫四項：目標（回答什麼、給誰、做什麼決策）、評估指標、成功標準、限制。使用者沒說的項目，提出建議並標明是建議，在審核點請使用者決定。理由：由 agent 自己挑目標，會最佳化錯的東西（DECISIONS 8）。
3. 填寫機器可讀區塊，與上面的文字一致：
   - `task_type`：`binary`、`multiclass`、`regression`、`analysis`（不建模）或 `forecast`。
   - `metric`：`roc_auc`、`f1_macro`、`accuracy`、`recall`、`precision`、`rmse`、`mae`、`r2`；`direction` 為 `max` 或 `min`；`success_threshold` 為數字。`analysis` 這三項為 `null`，成功標準寫在文字段。
   - 入口 B 挑出的 `analysis` 子流程例外（DECISIONS 134）：它在階段 7 用確認集重算一個估計值，所以必須填 `target`、`estimate`（`src/analyze.py` 輸出的估計值名稱，例如 `spearman_basket_items`）、`direction`（效果預期為正時 `max`，為負時 `min`）、`success_threshold`（確認集上的估計值要達到的數字，例如 B2 重現條件的「效果至少一半」）。`metric` 仍為 `null`。
   - `recall`、`precision` 需要 `positive_class`。
   - 成功標準有第二個條件時（例如「AUC ≥ 0.95 且在選定門檻下惡性 recall ≥ 0.95」），寫進 `additional_metrics`：`[{"metric": "recall", "threshold": null}]`。門檻要在階段 6 用開發集決定，進入階段 7 前填入。理由：測試集只能評估一次，`evaluate_holdout.py` 在同一次評估中計算這些指標；沒列出的指標之後無法補算。
   - `max_rounds` 預設 10。`group_column`、`time_column` 在資料有群組或時間欄位時必須填：同一實體（病人、顧客、來源、作者、網域）有多列時，`group_column` 就是那個欄位。理由：沒填時階段 4 會隨機切分，同一來源同時出現在兩邊。
4. 登記：`state.py add-artifact --flow <流程> --path task_brief.md`。
5. 給審核摘要，等使用者回覆，記錄確認，`state.py advance`。

## 檢查（`brief_complete`）

沒有「（待填）」；機器可讀區塊可解析；`task_type`、`goal`、`constraints`、`max_rounds` 有效；非分析任務的 `metric`、`direction`、`success_threshold`、`target` 有效；有父流程的分析任務的 `target`、`estimate`、`direction`、`success_threshold` 有效；階段 0 有使用者確認。
