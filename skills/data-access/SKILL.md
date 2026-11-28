---
name: data-access
description: Get data into a vibe-data-sci project as an immutable Parquet snapshot with a source record. Covers CSV and Excel files, relational databases (SQLite, PostgreSQL, MySQL), cloud warehouses (BigQuery, Snowflake, Redshift) and HTTP APIs. Use whenever the user points at a data file, a database or an API, before any profiling or modeling, and at stage 1 of the analysis workflow.
---

# Data access

Every source gives the same output: `data/raw/<name>.parquet` plus `data/raw/<name>.source.json` (source location, query, fetch time, row count, columns, sha256, sampling method). Both files are read-only. Reason: analysis and training read only the snapshot; the database contents change, so only the snapshot is reproducible (DECISIONS 13).

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

Always run the scripts with the project interpreter recorded in `project_profile.md`, written below as `<py>`; the plugin path is written as `${CLAUDE_PLUGIN_ROOT}`.

## Steps

1. **Measure the size first**:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type <type> --location <location> [--sql "<SELECT ...>"] [--target <target column>]
   ```

   It returns `recommendation`, one of three values:

   - `full`: fetch all of the data.
   - `sample`: the file is too big; fetch a sample with `suggested_sample_frac`. When `stratify` is `true`, add `--stratify <target column>`, because with class imbalance a simple random sample can miss the minority class.
   - `aggregate`: the database result is too big. Compute the profile statistics in the database with `GROUP BY`, `COUNT`, `AVG` (still through `snapshot.py`), and fetch a sample when you need row-level data.

2. **Take the snapshot**:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type <type> --location <location> [--sql "<SELECT ...>"] [--sample-frac F --stratify COL --seed 0]
   ```

   The name can use only letters, digits, `-` and `_`. When a snapshot with the same name already exists, the script refuses, because snapshots cannot change; to fetch again, use a new name and give the reason in `--note` of the source record.

3. **In a flow, register the artifact** (stage 1):

   ```sh
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <flow> --path data/raw/<name>.parquet
   ```

## Rules and reasons

- **SQL runs only through `snapshot.py` or `estimate_size.py`**. They accept only one `SELECT` or `WITH ... SELECT`, and open the connection in read-only mode. A hook blocks command line tools such as `sqlite3` and `psql`. Reason: the database is read-only (DECISIONS 15, 31).
- **The database account itself must be read-only**. Before the first connection, ask the user whether the account is read-only; if it is not, ask the user for a read-only account, and do not continue with a writable account. Reason: the checks in `snapshot.py` cannot block every way to write, so the account permissions are the last layer.
- **Passwords and keys go into no file and no command**. Put the connection URL in an environment variable and pass it with `--url-env <variable name>`; `project_profile.md` records only the variable name.
- **Record the sampling**. `snapshot.py` writes the method, fraction, seed and population row count into the source record; do not sample in any other way.
- **The test set is not a data source**. The scripts refuse files under `data/holdout/`.

## Details per source

Read the companion file for the source type:

- CSV, Excel, Parquet files: `sources/csv-excel.md`
- SQLite, PostgreSQL, MySQL: `sources/rdbms.md`
- BigQuery, Snowflake, Redshift: `sources/warehouse.md` (not verified with a real connection)
- HTTP API: `sources/api.md`
