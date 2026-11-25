# 雲端資料倉儲：BigQuery、Snowflake、Redshift

**狀態：未經實際連線驗證。** 這三種來源依官方文件寫成，沒有用真實帳號測試過（SPEC 13、DECISIONS 28）。第一次使用時，先用 `LIMIT 100` 的查詢試取，確認結果正確再取正式快照，並把「首次實際連線」記在來源紀錄的 `--note`。

共同規則：

- 帳號或服務帳戶必須只有讀取權限。第一次使用前問使用者確認。
- 金鑰與密碼只放在環境變數或各平台的標準憑證位置，不寫進專案。
- 查詢只能是一條 `SELECT`。倉儲依掃描量計費，篩選欄位與分區條件要寫進 SQL。第一版不做大查詢的成本門檻（DECISIONS 29），但仍先用 `estimate_size.py` 量筆數。

## BigQuery

- 需要 `google-cloud-bigquery` 與 `db-dtypes`，以及 `gcloud auth application-default login` 或 `GOOGLE_APPLICATION_CREDENTIALS`。
- 權限：服務帳戶給 `roles/bigquery.dataViewer` 與 `roles/bigquery.jobUser`，不給寫入角色。

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type bigquery --location <專案.資料集> --sql "SELECT ... FROM `proj.ds.table` WHERE ..."
```

## Snowflake

- 需要 `snowflake-connector-python[pandas]`。
- 連線設定是一個 JSON 物件（`account`、`user`、`authenticator` 或 `private_key_file`、`warehouse`、`database`、`schema`、`role`），放在環境變數，例如 `SNOWFLAKE_CONN`，用 `--url-env SNOWFLAKE_CONN` 傳入。
- 角色只能有 `USAGE` 與 `SELECT`。Snowflake 沒有工作階段層級的唯讀設定，唯讀只靠角色權限與 `snapshot.py` 的 `SELECT` 檢查。
- `estimate_size.py` 不支援 Snowflake；先用 `LIMIT` 取小快照量測。

## Redshift

- 走 PostgreSQL 協定：`sqlalchemy` 加 `redshift_connector` 或 `psycopg`，URL 放環境變數，`--source-type redshift --url-env <變數名>`。
- `snapshot.py` 設 `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`。帳號只給 `SELECT`。
