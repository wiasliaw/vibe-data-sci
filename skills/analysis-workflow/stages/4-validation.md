# 階段 4：驗證設計

**輸入**：快照、任務說明、資料概況。**產出**：封存的測試集、開發集、切分紀錄。**審核點**：否。

先決定怎麼驗證、先封存測試集，才開始碰特徵（DECISIONS 9）。

## 選切分方式

- 分類：`stratified`（預設）。
- 迴歸：`random`。
- 同一個實體有多列（病人、顧客、來源）：`group`，`--group-col` 指定群組欄位。同群組的列不能跨切分。
- 時間序列：`split_time.py`（M6）。
- 來自探索模式的流程：`--from-parent`，用父流程的確認集當測試集，不重新切分。純分析的子流程也要切分（DECISIONS 134），因為它在階段 7 用確認集確認發現。

## 做法

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split.py --flow <流程> --snapshot data/raw/<名稱>.parquet [--method group --group-col <欄位>] [--dedupe]
```

- 資料有完全重複的列時，`split.py` 拒絕切分，除非指定 `--dedupe`（先去重）或 `--keep-duplicates`（並在任務說明寫明理由）。理由：重複列跨切分就是洩漏。依階段 2 使用者的決定選擇。
- 測試集只能切一次。切錯了不能重切，停下來問使用者。

產出：`data/holdout/<流程>/test.parquet`（封存）、`data/interim/<流程>/train.parquet`（開發集）、`experiments/<流程>/split.json`。之後所有工作只用開發集；交叉驗證在開發集內做。

## 檢查（`holdout_sealed`）

切分紀錄存在；封存的測試集存在；開發集的 sha256 與紀錄相同；依群組切分時沒有群組跨兩邊。
