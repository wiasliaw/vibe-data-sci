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

進入一個階段時才讀它的附檔。純分析路徑跳過階段 4 與 6；入口 B 挑出的純分析子流程只跳過階段 6，在確認集上確認（DECISIONS 134）。`state.py` 自動處理。

## 推進

1. 開始新任務：`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry A`，記下回傳的流程編號（`a1`）。
2. 每個產出用 `state.py add-artifact --flow <流程> --path <檔案>` 登記到目前階段。
3. 階段做完：`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py advance --flow <流程>`。它先執行 `check_stage.py`，沒通過就列出缺什麼，狀態不變。照清單補齊，不要繞過。理由：檢查擋下的就是會讓結論不成立的漏洞。
4. 狀態檔不能直接編輯，掛鉤會擋；也不要用腳本改寫它，因為那會讓檢查失去意義。

## 執行程式

你只撰寫程式；執行程式的是執行器 `scripts/run.py`（DECISIONS 136）。Bash 只能執行外掛腳本與唯讀指令（`cat`、`ls`、`head`、`grep`、`jq` 等），掛鉤 `guard_exec.py` 擋下其他指令，包括 `python src/x.py`、`python -c`、重導寫檔與 here-document（DECISIONS 143）。理由：掛鉤看不到程式內部讀寫的路徑，只有作業系統的沙盒擋得住。

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> <檔案> [參數…]          # 專案內的 .py（含 tmp/ 的草稿）、notebooks/ 下的 notebook，或外掛的訓練腳本
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> -c "<程式碼>"            # 快速查看資料；程式碼存進該次執行的紀錄
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> --show                   # 有效的回合、最新狀態、smoke test、最近的執行
```

- 檔案寫在專案內，用 `Write` 工具建立：管線與預測程式放 `src/`，notebook 放 `notebooks/`，一次性的檢查或排查程式放 `tmp/`（例如 `tmp/check_dupes.py`），再用 `run.py --flow <流程> tmp/<檔名>.py` 執行。理由：執行器只執行專案內的檔案，並把它複製進該次執行的紀錄；`tmp/` 不在 `src/` 下，改它不會讓 smoke test 失效。不要把程式寫在 `/tmp` 或其他專案外的位置，也不要用 `-c "exec(open(...).read())"` 讀入任何程式檔（含 `tmp/` 的檔案），要執行就把檔案直接交給 `run.py`，因為執行器只複製它直接執行的檔案：沙盒不能讀 `/tmp`，掛鉤擋下在專案外寫 `.py`，而且這樣執行的程式碼不在紀錄中，結果無法追溯（DECISIONS 149、151、153）。沙盒不能寫 `tmp/`，程式要寫的檔案一律寫到 `$VDS_RUN_DIR`。外掛的 `smoke_test.py`、`train.py`、`train_torch.py`、`train_tf.py`、`finetune_torch.py`、`finetune_tf.py`、`backtest.py` 只能這樣執行，直接呼叫會被拒絕（DECISIONS 141）。
- 每次執行有自己的輸出資料夾 `experiments/<流程>/runs/<run_id>/`，執行器開始時印出路徑。參數中的 `{run_dir}` 換成這個路徑；程式內用環境變數 `VDS_RUN_DIR`。stdout 與 stderr 也存在那裡。
- 沙盒內不能讀 `data/holdout/` 與 `/tmp`，只能寫輸出資料夾；階段 5、6 另外可以寫 `checkpoints/<流程>/`。暫存檔寫到 `$VDS_RUN_DIR/.tmp`（`TMPDIR` 已指到這裡），執行結束後刪除，所以要保留的檔案寫到 `$VDS_RUN_DIR`（DECISIONS 149、150）。執行器在執行前把被執行的檔案複製到輸出資料夾的 `source/`，紀錄的雜湊就是這份複製品的雜湊（DECISIONS 152）。要放進報告的數字與圖先寫到輸出資料夾，再用 `Write` 寫報告，並寫出 `run_id`。
- 執行結束時，執行器在 `logs/runs.jsonl` 寫一筆紀錄。階段檢查與 `evaluate_holdout.py` 只採用成功（`exit_code` 為 0）、輸出未被改過的執行（DECISIONS 142）。輸出資料夾、檢查點與紀錄檔不能用 `Write` 或 `Edit` 修改，掛鉤會擋。
- 執行失敗時（例如 `PermissionError`），讀錯誤訊息再修程式。不要嘗試繞過沙盒；那代表程式碰了不該碰的檔案。
- 外掛的其他腳本（`state.py`、`snapshot.py`、`profile.py`、`split.py`、`evaluate_holdout.py` 等）照舊直接執行。

## 審核點

到階段 0、2、7 時，寫一頁摘要，固定三段：做了什麼、發現什麼、需要你決定什麼。然後結束這一回合，等使用者回覆。不要替使用者決定，也不要自己確認。

使用者回覆後，vibe-data-sci 會在脈絡中告訴你那則訊息的 `prompt_id`。用它記錄確認：

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py confirm --flow <流程> --prompt-id <prompt_id> --decision "<使用者的決定，一句話>"
```

只接受進入該階段之後的使用者訊息；背景工作的回報不算。使用者要求修改時，先修改再重新給摘要，不要記錄確認。

使用者在該階段開始之後明確授權由你判斷（例如「依你的判斷」「照你的建議」），而你已在摘要中提出具體建議時：採用那個建議，用授權的那則訊息記錄確認，`--decision` 寫成「使用者授權依建議：<建議內容>」。理由：決定仍然來自使用者，只是由使用者交給你；反覆要求使用者重述同一個選擇，不會讓結果更正確。進入該階段之前的訊息不算授權。

## 共用規則

- **測試集在階段 4 封存，只在階段 7 經由 `evaluate_holdout.py` 使用一次**。`data/holdout/` 不能讀，`src/` 與 `notebooks/` 不能出現 `holdout` 這個字。理由：看過測試集的模型選擇會讓測試分數失真。
- **所有轉換只用訓練集擬合**（補值、標準化、編碼）。
- **結果好得不合理時，先懷疑洩漏，再回報**。
- **先做基準模型**；每輪只改一件事並記錄；固定隨機種子。
- **同一個錯誤最多重試 3 次**（DECISIONS 43），超過就停下來寫明狀況。訓練失敗時交給 `debugger` 子代理排查。
- **不得為了通過檢查而降低標準**：不刪檢查、不改門檻、不改寫審查結論。過不了就停下來問使用者。
- 不得在 `claude -p` 中執行過夜訓練；長時間訓練在互動式對話中以背景 Bash 執行（model-training 技能）。
