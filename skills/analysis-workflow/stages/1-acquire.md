# Stage 1: Data acquisition

**Input**: the data sources in the task brief. **Output**: Parquet snapshots in `data/raw/` and their source records. **Review point**: no.

## Steps

Follow the data-access skill: measure the size with `estimate_size.py` first, then take a snapshot with `snapshot.py`. Register each snapshot:

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <flow> --path data/raw/<name>.parquet
```

## Check (`snapshot_with_source_record`)

At least one registered snapshot; each one has a source record with all fields (an SQL source needs its query); the file sha256 matches the record; the file has no write permission.
