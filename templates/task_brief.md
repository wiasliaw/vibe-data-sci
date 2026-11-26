# 任務說明

階段 0 的產出。目標、評估指標、成功標準、限制四項齊全，使用者確認後才進入階段 1。文末的機器可讀區塊由腳本讀取（`split.py`、`train.py`、`evaluate_holdout.py`），內容必須與上面的文字一致。

## 目標

（待填）要回答什麼問題、結果給誰用、用來做什麼決策。

## 評估指標

（待填）用哪個指標、為什麼這個指標對應上面的決策。

## 成功標準

（待填）指標達到多少算成功；與什麼基準比較。

## 限制

（待填）資料範圍、時間、可用欄位、不能使用的資訊、運算資源。沒有限制時寫「無」。

## 建模輪數上限

預設 10 輪（DECISIONS 43）。使用者另有指定時改寫這一段與機器可讀區塊的 `max_rounds`。

## 機器可讀區塊

<!-- vds-brief:begin -->
```json
{
  "goal": "（待填）",
  "task_type": "（待填：binary、multiclass、regression、analysis 或 forecast）",
  "target": "（待填：目標欄位；analysis 可為 null）",
  "positive_class": null,
  "metric": "（待填：roc_auc、f1_macro、accuracy、recall、precision、rmse、mae、r2 之一；analysis 為 null）",
  "direction": "（待填：max 或 min）",
  "success_threshold": "（待填：數字）",
  "constraints": ["（待填）"],
  "max_rounds": 10,
  "additional_metrics": [],
  "estimate": null,
  "group_column": null,
  "time_column": null
}
```
<!-- vds-brief:end -->
