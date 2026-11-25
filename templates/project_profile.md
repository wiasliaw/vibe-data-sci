# 專案環境

由 `/vibe-data-sci:init` 的 `probe_env.py` 產生，偵測時間 {{probed_at}}。硬體或環境變更後重新執行 init。各技能讀取文末的機器可讀區塊，不要手動修改該區塊；要改資料記憶體預算，用 `probe_env.py --write --memory-budget-mb <N>`。

## 硬體

- 作業系統：{{os}}（{{arch}}）
- CPU：{{cpu}}
- 記憶體：{{memory}}
- 可用磁碟空間：{{disk}}

GPU：

{{gpus}}

## Python 環境

- 專案直譯器：{{python}}。資料與訓練腳本一律用這個直譯器執行。

框架與 GPU 後端：

{{frameworks}}

## 資料

- 資料記憶體預算：{{budget}}。`estimate_size.py` 用它決定全量載入、抽樣或在資料庫端彙總。

## 資料來源

資料來源設定列在機器可讀區塊的 `sources`。連線密碼與金鑰不寫在這裡，只記錄存放它們的環境變數名稱。

## 機器可讀區塊

{{machine_block}}
