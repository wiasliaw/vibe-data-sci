# 階段 6：建模迴圈

**輸入**：特徵、任務說明。**產出**：每輪的實驗紀錄、最佳模型的檢查點。**審核點**：否。

依 model-training 技能。表格路徑讀 `tabular.md`，神經網路讀 `neural.md`。

## 規則

- 第 1 輪是基準模型（`dummy`、`logreg`、`ridge`、`linear`），`train.py` 會擋下其他模型。
- 每輪只改一件事，`--change` 寫明改了什麼。
- 停止條件（三者任一）：交叉驗證達到成功標準；連續兩輪沒有改善；到達 `max_rounds`。每輪的訓練腳本在該次執行輸出資料夾的 `status.json` 的 `stop` 欄回報；`run.py --flow <流程> --show` 列出所有有效的回合與最新狀態。只有成功的執行算一輪（DECISIONS 142）。
- 可以回到階段 5 改特徵（改完要重跑 smoke test 與洩漏審查），但不能碰測試集。
- 交叉驗證的分數好得不合理時（例如單一特徵幾乎完美），先懷疑洩漏，交給 `leakage-reviewer` 再審。

## 檢查（`modeling_stopped`）

至少一輪且第 1 輪是基準；輪數不超過上限；有停止條件成立；最佳輪有檢查點，且是成功執行寫出的檔案；`src/predict.py` 存在；smoke test 仍對應目前的 `src/`。
