# 關聯式資料庫：SQLite、PostgreSQL、MySQL

狀態：SQLite 已實測。PostgreSQL 與 MySQL 有實作，但沒有在真實伺服器上驗證。

## SQLite

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type sqlite --location /path/db.sqlite --sql "SELECT ..." 
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type sqlite --location /path/db.sqlite --sql "SELECT ..."
```

連線用 `file:<path>?mode=ro` 開啟並設 `PRAGMA query_only = ON`，資料庫檔案不會被改動。

## PostgreSQL、MySQL

1. 請使用者把連線 URL 放進環境變數，例如 `export PG_URL='postgresql+psycopg://user@host/db'`。密碼不要出現在對話或指令裡。
2. 問使用者帳號是否唯讀。不是就停下來，請使用者提供唯讀帳號。
3. 專案直譯器需要 `sqlalchemy` 與驅動（`psycopg` 或 `pymysql`）。沒有時請使用者安裝。
4. 取數：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type postgres --location <資料庫的描述> --url-env PG_URL --sql "SELECT ..."
   ```

`snapshot.py` 在 PostgreSQL 設 `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`，在 MySQL 設 `SET SESSION TRANSACTION READ ONLY`。來源紀錄的 `location` 只記錄 `env:<變數名>`，不記錄 URL。

## 查詢的寫法

- 只能一條 `SELECT` 或 `WITH ... SELECT`。多條語句、寫入語句、`SELECT ... INTO` 都會被拒絕。
- 結果太大時（`estimate_size.py` 回傳 `aggregate`），先用 `GROUP BY` 在資料庫端彙總做概況，需要逐列資料時再用 `--sample-frac` 抽樣。
- 篩選條件寫進 SQL，不要取全表再在 pandas 裡篩，理由是減少傳輸量與資料庫負擔。
