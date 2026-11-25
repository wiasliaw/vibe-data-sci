# 階段 1：資料取得

**輸入**：任務說明中的資料來源。**產出**：`data/raw/` 的 Parquet 快照與來源紀錄。**審核點**：否。

## 做法

依 data-access 技能：先用 `estimate_size.py` 量大小，再用 `snapshot.py` 取快照。每份快照登記：

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <流程> --path data/raw/<名稱>.parquet
```

## 檢查（`snapshot_with_source_record`）

至少一份登記的快照；每份有來源紀錄，欄位齊全（SQL 來源要有查詢）；檔案 sha256 與紀錄相同；檔案沒有寫入權限。
