---
name: data-access
description: Get data into a vibe-data-sci project as an immutable Parquet snapshot with a source record. Covers CSV and Excel files, relational databases (SQLite, PostgreSQL, MySQL), cloud warehouses (BigQuery, Snowflake, Redshift) and HTTP APIs. Use whenever the user points at a data file, a database or an API, before any profiling or modeling, and at stage 1 of the analysis workflow.
---

# 取數

每個來源都產生同樣的輸出：`data/raw/<名稱>.parquet` 加上 `data/raw/<名稱>.source.json`（來源位置、查詢語法、取數時間、筆數、欄位、sha256、抽樣方式）。兩個檔案都是唯讀。理由：分析與訓練只讀快照，資料庫內容會變，快照才可重現（DECISIONS 13）。

腳本一律用 `project_profile.md` 記錄的專案直譯器執行，下文寫成 `<py>`，路徑寫成 `${CLAUDE_PLUGIN_ROOT}`。指令要單獨一條，不要加 `cd`、管線或 `&&`，因為只有完全符合 `excludedCommands` 的指令才在沙盒外執行；在沙盒內 `snapshot.py` 寫不進 `data/raw/`，會出現 `PermissionError`。

## 步驟

1. **先量大小**：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type <類型> --location <位置> [--sql "<SELECT ...>"] [--target <目標欄位>]
   ```

   它回傳 `recommendation`，三者之一：

   - `full`：全量取數。
   - `sample`：檔案太大，用 `suggested_sample_frac` 抽樣取數。`stratify` 為 `true` 時加 `--stratify <目標欄位>`，因為類別不平衡時簡單抽樣可能抽不到少數類別。
   - `aggregate`：資料庫結果太大。概況統計用 `GROUP BY`、`COUNT`、`AVG` 在資料庫端算（仍經由 `snapshot.py`），需要逐列資料時再抽樣取數。

2. **取快照**：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type <類型> --location <位置> [--sql "<SELECT ...>"] [--sample-frac F --stratify COL --seed 0]
   ```

   名稱只能用英數字、`-`、`_`。同名快照已存在時會被拒絕，因為快照不可修改；要重取就換一個名稱，並在來源紀錄的 `--note` 說明原因。

3. **在流程中時登記產出**（階段 1）：

   ```sh
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <流程> --path data/raw/<名稱>.parquet
   ```

## 規則與理由

- **SQL 只經由 `snapshot.py` 或 `estimate_size.py` 執行**。它們只接受一條 `SELECT` 或 `WITH ... SELECT`，連線以唯讀模式開啟。`sqlite3`、`psql` 等命令列工具會被掛鉤擋下。理由：資料庫唯讀（DECISIONS 15、31）。
- **資料庫帳號本身必須唯讀**。第一次連線前問使用者帳號是否唯讀；不是的話，請使用者提供唯讀帳號，不要用可寫帳號繼續。理由：`snapshot.py` 的檢查擋不住所有寫入方式，帳號權限才是最後一層。
- **密碼與金鑰不寫進任何檔案或指令**。連線 URL 放在環境變數，用 `--url-env <變數名>` 傳入；`project_profile.md` 只記錄變數名稱。
- **抽樣要記錄**。`snapshot.py` 會把方式、比例、種子、母體筆數寫進來源紀錄，不要用其他方式抽樣。
- **測試集不是資料來源**。`data/holdout/` 下的檔案會被拒絕。

## 各來源的細節

依來源類型讀對應的附檔：

- CSV、Excel、Parquet 檔案：`sources/csv-excel.md`
- SQLite、PostgreSQL、MySQL：`sources/rdbms.md`
- BigQuery、Snowflake、Redshift：`sources/warehouse.md`（未經實際連線驗證）
- HTTP API：`sources/api.md`
