# File sources: CSV, Excel, Parquet

Status: tested (`--source-type csv`, `excel`, `parquet`).

## CSV

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type csv --location /path/data.csv --target <target column>
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type csv --location /path/data.csv
```

- The script streams the file in batches of 200,000 rows, so it can sample a file that is over the memory budget without loading it whole.
- pandas infers the column types; numbers with thousands separators are read as text. Do not fix this when you fetch: the snapshot keeps the data as it is, and the fix goes into the cleaning pipeline of stage 5. Reason: the snapshot is the record of the raw data.
- Reading fails when the encoding is not UTF-8. Then tell the user that the file encoding is a problem; do not save a copy of the file and fetch the copy, because the source record must point to the original file.

## Excel

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type excel --location /path/book.xlsx --sheet all
```

- `--sheet all` (the default) stacks all sheets and adds a `_sheet` column that records the source sheet. When the sheets have different columns, take one snapshot per sheet instead: `--sheet <sheet name>`.
- The whole file is read into memory, and sampling is not supported; when it is over the budget, ask the user to save it as CSV first.

## Parquet

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type parquet --location /path/data.parquet
```

The script streams the file in batches, and supports sampling.
