# Data access (snapshots)

Every source becomes `data/raw/<name>.parquet` plus `data/raw/<name>.source.json`, both mode 0444. `estimate_size.py` picks full, sample or aggregate first.

## Sub-features

- `access-estimate`: `estimate_size.py` returns `full`, `sample` or `aggregate`, with `suggested_sample_frac` and `stratify`.
- `access-snapshot-file`: CSV (streamed), Excel (all sheets with `_sheet`), Parquet.
- `access-snapshot-sql`: SQLite read-only; one `SELECT` only; write statements refused.
- `access-api`: one HTTP GET of JSON, `--json-path` to the record list.
- `access-immutable`: an existing name is refused; a source inside `data/holdout/` is refused.

## How to get to it (user POV)

The user names a file, a database or a URL and asks for a snapshot or a profile.

## Driving it with verify-vibe-data-sci

- **Evals.** `run_evals.py --task m3-csv-dirty --task m3-sqlite --task m3-excel --task m3-large-sample`.
- **Suite.** Cases `snapshot csv` through `estimate_size full under budget`.
- **API.** Serve a JSON file with `python3 -m http.server 8765 --directory <dir>` (record its PID, kill that PID after), then `snapshot.py --source-type api --location http://127.0.0.1:8765/<file> --json-path <path>`.

## Gotchas

- In a sandboxed session the command must match the `excludedCommands` entry exactly: `<profile interpreter> <plugin>/skills/data-access/scripts/snapshot.py ...`, no `cd`, pipe or `&&`. Otherwise it runs sandboxed and fails on `data/raw/`.
- PostgreSQL, MySQL, BigQuery, Snowflake and Redshift paths are not verified against real servers.
