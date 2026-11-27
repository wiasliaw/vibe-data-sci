---
name: data-profiling
description: Profile a tabular dataset and write the profile report with its suspicion list - column types, missing values, distributions, outliers, duplicates, format inconsistencies, numbers stored as text, the relation of each column to the target, and possible leaks. Use at stage 2 of the analysis workflow, or on its own whenever the user asks what is in a dataset or whether it is clean.
---

# 資料概況

產出兩份檔案，`reports/profile_<名稱>.md`（報告與疑點清單）與 `reports/profile_<名稱>.json`（所有數字）。可以單獨使用，不需要走完整流程。影像與文字資料另外跑 `profile_media.py --kind image|text`，輸出 `reports/profile_<名稱>_media.md`，疑點編號 M01 起；data-profiler 把它併入概況報告的疑點清單。

## 步驟

1. 資料必須先成為快照（data-access 技能）。只讀 `data/raw/` 的快照，不讀 `data/holdout/`。
2. 把工作交給子代理 `data-profiler`，告訴它流程編號（若有）、快照路徑、目標欄位（若有）、使用者描述的資料背景。理由：概況輸出很長，子代理把細節寫進檔案，主對話只拿摘要（SPEC 7.3）。
3. 子代理會執行：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-profiling/scripts/profile.py --input data/raw/<名稱>.parquet --target <目標欄位> --project .
   ```

   然後補上報告中所有（待填）的段落：每列代表什麼、每個欄位的意義、需要使用者確認的事項。它可以新增疑點（編號 A01 起），不能刪除 `profile.py` 找到的疑點。
4. 在流程中時登記產出（階段 2）：

   ```sh
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py add-artifact --flow <流程> --path reports/profile_<名稱>.md
   ```

5. 向使用者回報：用子代理的摘要，列出疑點與建議處理，請使用者決定。

## 階段 2 的檢查

`check_stage.py` 在階段 2 要求：每份快照都有報告；報告沒有（待填）殘留；`profile_<名稱>.json` 的每個疑點編號都出現在報告的疑點清單。理由：程式找到的問題不能在撰寫時消失，處理方式由使用者在審核點決定。

## 判讀提醒

- `possible_leak`：一個欄位單獨就幾乎完全預測目標。先問它在預測當下是否已知；名稱看起來像結果、審核、事後狀態的欄位，多半是洩漏。結果好得不合理時，先懷疑洩漏再回報（SPEC 8）。
- `duplicate_rows`：要在階段 4 切分前決定是否去重，否則同一筆資料會同時進入訓練集與測試集。
- `id_like`：識別碼不要當特徵；若同一個實體有多列，切分要依群組。
- 統計基於抽樣時，報告的「來源」段會寫明；抽樣比例低時，罕見類別與極端值可能沒被看到。
