# 階段 8：交付

**輸入**：所有前面的產出。**產出**：可從頭重跑的 notebook、一頁摘要。**審核點**：否。

依 notebook 技能。

1. 寫 `notebooks/<流程>_delivery.py`（jupytext percent 格式）：載入開發集、執行管線、重現最佳一輪的交叉驗證、讀 `reports/<流程>/test_metrics.json` 呈現測試集結果。不得出現 `holdout`，不得重新評估測試集。
2. 從頭執行：`<py> ${CLAUDE_PLUGIN_ROOT}/skills/notebook/scripts/run_notebook.py notebooks/<流程>_delivery.py`。失敗就修到通過。
3. 寫 `reports/<流程>/summary.md`（範本 `templates/summary.md`），一頁以內。
4. 登記 `notebooks/<流程>_delivery.ipynb` 與摘要，`advance`。流程進入 `done`。

## 檢查（`delivered`）

登記的 notebook 有 `run_notebook.py` 的成功紀錄，且之後沒被修改；摘要完整；`src/`、`notebooks/` 沒有 `holdout`。
