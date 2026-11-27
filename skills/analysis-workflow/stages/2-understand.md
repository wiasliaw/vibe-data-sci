# 階段 2：資料理解

**輸入**：快照。**產出**：每份快照的 `reports/profile_<名稱>.md` 與 `.json`。**審核點**：是。

## 做法

1. 依 data-profiling 技能，把每份快照與流程編號交給 `data-profiler` 子代理。它執行 `profile.py`，補完所有「（待填）」。
2. 登記每份報告：`state.py add-artifact --flow <流程> --path reports/profile_<名稱>.md`。
3. 審核摘要列出疑點與建議處理，特別是：
   - 完全重複的列要不要刪（決定 `split.py` 的 `--dedupe`）。
   - `possible_leak` 的欄位在預測當下是否已知。
   - 識別碼或群組欄位（決定是否依群組切分）。
4. 使用者的決定寫進 `task_brief.md` 的限制段（例如「刪除重複列」「排除 X 欄」），並用 `state.py note` 記錄。

## 檢查（`profile_report_complete`）

每份快照都有報告；沒有「（待填）」；`profile.py` 找到的每個疑點編號都在疑點清單；階段 2 有使用者確認。
