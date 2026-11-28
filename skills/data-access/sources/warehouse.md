# Cloud data warehouses: BigQuery, Snowflake, Redshift

**Status: not verified with a real connection.** These three sources follow the official documentation, and no real account has tested them (SPEC 13, DECISIONS 28). On first use, first fetch a trial with a `LIMIT 100` query, confirm that the result is correct, then take the real snapshot, and record "first real connection" in `--note` of the source record.

Shared rules:

- The account or service account must have read permission only. Before the first use, ask the user to confirm this.
- Keys and passwords go only into environment variables or the standard credential location of each platform, not into the project.
- A query can be only one `SELECT`. Warehouses bill by the amount of data scanned, so put the column selection and the partition conditions in the SQL. The first version has no cost threshold for large queries (DECISIONS 29), but still measure the row count with `estimate_size.py` first.

## BigQuery

- Needs `google-cloud-bigquery` and `db-dtypes`, and `gcloud auth application-default login` or `GOOGLE_APPLICATION_CREDENTIALS`.
- Permissions: give the service account `roles/bigquery.dataViewer` and `roles/bigquery.jobUser`, and no write role.

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type bigquery --location <project.dataset> --sql "SELECT ... FROM `proj.ds.table` WHERE ..."
```

## Snowflake

- Needs `snowflake-connector-python[pandas]`.
- The connection settings are one JSON object (`account`, `user`, `authenticator` or `private_key_file`, `warehouse`, `database`, `schema`, `role`) in an environment variable, for example `SNOWFLAKE_CONN`, passed with `--url-env SNOWFLAKE_CONN`.
- The role can have only `USAGE` and `SELECT`. Snowflake has no session-level read-only setting, so read-only rests only on the role permissions and the `SELECT` check in `snapshot.py`.
- `estimate_size.py` does not support Snowflake; take a small snapshot with `LIMIT` first to measure.

## Redshift

- Uses the PostgreSQL protocol: `sqlalchemy` plus `redshift_connector` or `psycopg`, the URL in an environment variable, `--source-type redshift --url-env <variable name>`.
- `snapshot.py` sets `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`. Give the account only `SELECT`.
