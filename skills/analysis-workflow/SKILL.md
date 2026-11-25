---
name: analysis-workflow
description: Run a data analysis or modeling task end to end in a vibe-data-sci project, from problem definition (stage 0) to a delivered notebook (stage 8), with review points where the user decides. Use when the user asks a question to answer with data, asks to predict or forecast something, or asks to "use the full vibe-data-sci workflow". For open-ended "what patterns are in this data" requests use data-exploration instead.
---

# 分析流程（入口 A）

狀態檔 `logs/workflow_state.json` 是唯一的真相來源。每次開工先讀它，不靠對話記憶判斷進度：

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py show
```

專案還沒有 `project_profile.md` 時，先執行 init 技能。專案直譯器在 `project_profile.md` 的機器可讀區塊（`"executable"`），下文寫成 `<py>`。

## 階段

| 階段 | 讀哪個附檔 | 審核點 |
|---|---|---|
| 0 問題定義 | `stages/0-problem.md` | 是 |
| 1 資料取得 | `stages/1-acquire.md` | 否 |
| 2 資料理解 | `stages/2-understand.md` | 是 |
| 3 分流 | `stages/3-route.md` | 否 |
| 4 驗證設計 | `stages/4-validation.md` | 否 |
| 5 清洗與特徵 | `stages/5-features.md` | 否 |
| 6 建模迴圈 | `stages/6-modeling.md` | 否 |
| 7 評估與解讀 | `stages/7-evaluation.md` | 是 |
| 8 交付 | `stages/8-delivery.md` | 否 |

進入一個階段時才讀它的附檔。純分析路徑跳過階段 4 與 6（`state.py` 自動處理）。

## 推進

1. 開始新任務：`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry A`，記下回傳的流程編號（`a1`）。
2. 每個產出用 `state.py add-artifact --flow <流程> --path <檔案>` 登記到目前階段。
3. 階段做完：`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py advance --flow <流程>`。它先執行 `check_stage.py`，沒通過就列出缺什麼，狀態不變。照清單補齊，不要繞過。理由：檢查擋下的就是會讓結論不成立的漏洞。
4. 狀態檔不能直接編輯，掛鉤與沙盒都會擋。

## 審核點

到階段 0、2、7 時，寫一頁摘要，固定三段：做了什麼、發現什麼、需要你決定什麼。然後結束這一回合，等使用者回覆。不要替使用者決定，也不要自己確認。

使用者回覆後，vibe-data-sci 會在脈絡中告訴你那則訊息的 `prompt_id`。用它記錄確認：

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py confirm --flow <流程> --prompt-id <prompt_id> --decision "<使用者的決定，一句話>"
```

只接受進入該階段之後的使用者訊息；背景工作的回報不算。使用者要求修改時，先修改再重新給摘要，不要記錄確認。

## 共用規則

- **測試集在階段 4 封存，只在階段 7 經由 `evaluate_holdout.py` 使用一次**。`data/holdout/` 不能讀，`src/` 與 `notebooks/` 不能出現 `holdout` 這個字。理由：看過測試集的模型選擇會讓測試分數失真。
- **所有轉換只用訓練集擬合**（補值、標準化、編碼）。
- **結果好得不合理時，先懷疑洩漏，再回報**。
- **先做基準模型**；每輪只改一件事並記錄；固定隨機種子。
- **同一個錯誤最多重試 3 次**（DECISIONS 43），超過就停下來寫明狀況。訓練失敗時交給 `debugger` 子代理排查。
- **不得為了通過檢查而降低標準**：不刪檢查、不改門檻、不改寫審查結論。過不了就停下來問使用者。
- 不得在 `claude -p` 中執行過夜訓練；長時間訓練在互動式對話中以背景 Bash 執行（model-training 技能）。

## 外掛腳本的執行方式

外掛腳本列在沙盒的 `excludedCommands`，只有指令完全符合時才在沙盒外執行：`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py ...`、`<py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/split.py ...`、`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/evaluate_holdout.py ...`。不要在前面加 `cd`，不要接管線或 `&&`。出現 `PermissionError` 時，先檢查指令寫法。
