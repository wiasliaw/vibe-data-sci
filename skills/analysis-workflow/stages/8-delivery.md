# 階段 8：交付

**輸入**：所有前面的產出。**產出**：可從頭重跑的 notebook、一頁摘要。**審核點**：否。

依 notebook 技能。

1. 寫 `notebooks/<流程>_delivery.py`（jupytext percent 格式）：載入開發集、執行管線、重現最佳一輪的交叉驗證、讀 `reports/<流程>/test_metrics.json` 呈現測試集結果。不得出現 `holdout`，不得重新評估測試集。
2. 從頭執行：`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> notebooks/<流程>_delivery.py`。執行器在沙盒中執行它並寫出 `notebooks/<流程>_delivery.ipynb`。失敗就修到通過。
3. 寫 `reports/<流程>/summary.md`（範本 `templates/summary.md`），一頁以內。
4. 登記 `notebooks/<流程>_delivery.ipynb` 與摘要，`advance`。流程進入 `done`。

## 檢查（`delivered`）

每個登記的 notebook 最近一次經由執行器的執行成功，原始檔之後沒改，交付的 `.ipynb` 就是那次執行寫出的檔案；摘要完整；`src/`、`notebooks/` 沒有 `holdout`。
