# 檔案來源：CSV、Excel、Parquet

狀態：已實測（`--source-type csv`、`excel`、`parquet`）。

## CSV

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type csv --location /path/data.csv --target <目標欄位>
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type csv --location /path/data.csv
```

- 以每批 20 萬列串流讀取，超過記憶體預算的檔案也能抽樣，不會整份載入。
- 欄位型態由 pandas 推斷；數字中有千分位逗號時會被讀成文字。不要在取數時修正，快照保留原貌，修正寫進階段 5 的清洗管線。理由：快照是原始資料的紀錄。
- 編碼不是 UTF-8 時讀取會失敗。這時告訴使用者檔案編碼有問題，不要另存檔案再取數，因為來源紀錄要指向原始檔案。

## Excel

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type excel --location /path/book.xlsx --sheet all
```

- `--sheet all`（預設）把所有工作表疊在一起，加上 `_sheet` 欄位記錄來源工作表。工作表欄位不同時，改成每個工作表各取一份快照：`--sheet <工作表名稱>`。
- 整份讀進記憶體，不支援抽樣；超過預算時請使用者先另存成 CSV。

## Parquet

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <名稱> --source-type parquet --location /path/data.parquet
```

以批次串流讀取，支援抽樣。
