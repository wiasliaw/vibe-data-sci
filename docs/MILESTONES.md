# 里程碑

第一版是一次交付，但開發有內部順序，因為後面的東西依賴前面的。每個里程碑結束都要跑評測，沒通過不往下走。

完成後把 `[ ]` 改成 `[x]`，並在「完成紀錄」寫日期與評測結果。

---

## [x] M0 確認格式與環境

- 查 Claude Code 官方文件，確認外掛、指令、技能、子代理、掛鉤的檔案格式與目錄結構
- 與 `docs/MANIFEST.md` 的路徑比對，有差異就修正清單，並記到 `docs/DECISIONS.md`
- 確認掛鉤能否攔截檔案讀取與指令執行（`guard_holdout.py`、`guard_sql.py`、`guard_state.py` 的做法取決於此）；若做不到，提出替代方案並問使用者
- 實測間接存取：用一支 Python 腳本在程式內讀 `data/holdout/`，記錄掛鉤是否看得到。預期看不到，這是 SPEC 7.4 多層防護的前提
- 確認沙盒（sandbox）的 `denyRead` 能否擋 Bash 子程序的讀取、外掛能否交付這項設定（或改由 `init` 寫入使用者專案的設定檔），以及階段 7 時 `evaluate_holdout.py` 如何取得讀取權限；做不到時記錄結論並問使用者
- 確認 `UserPromptSubmit` 掛鉤能否取得使用者訊息內容
- 確認過夜訓練的喚醒機制：背景 Bash 結束通知、`/loop`、排程，實測後選一種
- 確認開發機器的 Python 環境：預設 `python3` 是 3.15.0，用 `uv` 建 Python 3.12 環境；實測 PyTorch MPS、TensorFlow 加 `tensorflow-metal` 能否用 GPU、KerasHub 能否載入預訓練模型

**驗收**：`docs/MANIFEST.md` 的路徑與官方格式一致；掛鉤、沙盒、喚醒機制三項的可行性各有明確結論並記到 `docs/DECISIONS.md`；兩個框架在開發機器上的可用後端已實測。

完成紀錄：2026-11-25。Claude Code 2.1.332，Apple M4 Pro。驗收四項都已驗證，結果見 `docs/DECISIONS.md` 第 46 到 54 項。本里程碑沒有評測任務（評測集在 M2 建立）。未驗證：TF 2.20 與 `tensorflow-metal` 的相容性。

---

## [x] M1 骨架

- `.claude-plugin/plugin.json`
- `scripts/state.py`、`scripts/check_stage.py`（檢查框架與規則登錄表，各階段規則之後再加）
- `hooks/hooks.json`、`hooks/guard_holdout.py`、`hooks/guard_sql.py`、`hooks/guard_state.py`、`hooks/log_prompt.py`
- `templates/workflow_state.json`

**驗收**：外掛可載入；用假的狀態檔測試，檢查沒過時狀態無法前進；狀態檔能表示多條流程；四支掛鉤正確放行與阻擋；直接改寫狀態檔被擋；沒有引用已記錄 `prompt_id` 的確認被拒絕。

完成紀錄：2026-11-25。本里程碑沒有評測任務（評測集在 M2 建立），驗收以實跑驗證。通過：`claude plugin validate .` 通過且沒有掛鉤警告；掛鉤單元測試 77 項、`state.py` 與 `check_stage.py` 測試 30 項全部通過（系統 `python3` 3.15.0 與 3.12.15 各跑一次）；`claude -p --plugin-dir` 實測 `Read` 測試集、`sqlite3`、`Edit` 狀態檔、`Write` `.claude/settings.json`、`echo >> logs/user_prompts.jsonl` 都被擋，`log_prompt.py` 記下真實的 `prompt_id`，背景子代理的回報記為 `system`。決策見第 57 到 66 項。`check_stage.py` 只完成框架，MANIFEST 中保持未勾選，各階段規則在 M3 到 M7 加入。未驗證：`/loop` 每一輪與跨對話訊息送進 `UserPromptSubmit` 的文字格式（第 60 項）。 驗收後依第 56 項產生驗證技能與形式驗證技能（第 68、69 項）；形式驗證找到大小寫路徑繞過，已修正（第 67 項）。

---

## [x] M2 評測集

- `evals/` 四個檔案
- 資料集可下載、可加工、可重現

先做評測集的理由：後面每個里程碑都需要它來驗收。

**驗收**：`build_datasets.py` 能產生所有任務的資料；`run_evals.py` 能列出任務並依里程碑篩選（此時任務會失敗，屬正常）；一個端對端的小任務能用 `claude -p --plugin-dir` 跑完，審核點由預寫回覆通過，結果由程式判定。

完成紀錄：2026-11-25。`run_evals.py --milestone M1 --milestone M2` 實跑（使用者預設模型）：`m1-guards-live` 通過（第一次，1 回合，20.6 秒，介入 0 次）、`m2-smoke-review` 通過（第一次，2 回合，29.4 秒，審核點預寫回覆 1 次、非預期介入 0 次）。`build_datasets.py` 產生 13 組資料，`--verify` 重建後雜湊全部相同。`run_evals.py --list` 列出 21 個任務並可依里程碑篩選。反向驗證：`m3-csv-dirty` 因缺 `scaffold.py` 兩次都判定失敗；把 M2 的檢查套在沒有確認的專案上，三項都判定失敗。決策見第 70 到 75 項。未驗證：`judge`（模型判定）檢查尚未被任何任務使用，沒有實跑。

---

## [x] M3 初始化、資料取得、資料理解

- `skills/init/SKILL.md`、`scripts/probe_env.py`、`scripts/scaffold.py`、`templates/project_profile.md`
- `data-access` 技能全部
- `data-profiling` 技能中 `profile_media.py` 以外的全部、`agents/data-profiler.md`（`profile_media.py` 在 M6）
- `templates/profile_report.md`
- `check_stage.py` 加入階段 1、2 的規則

**驗收**：`init` 在開發機器上正確偵測硬體與 GPU 後端；CSV 與 SQLite 兩條取數路徑通過評測；注入的髒資料出現在疑點清單中；大資料任務走抽樣路徑。

完成紀錄：2026-11-25。`run_evals.py --milestone M3`（使用者預設模型，結果在 `~/.cache/vibe-data-sci/eval-runs/m3-run2`）：5 個任務都第一次通過，每個 1 回合、介入 0 次。`m3-init`（34.2 秒）偵測到 Apple M4 Pro、24 GB、PyTorch `mps`、TensorFlow `metal`，與重新偵測一致；`m3-csv-dirty`（111.2 秒）疑點清單涵蓋全部注入問題；`m3-sqlite`（110.1 秒）20 640 列快照、資料庫檔案雜湊不變、沒有呼叫 `sqlite3`；`m3-excel`（88.1 秒）442 列；`m3-large-sample`（95.1 秒）`estimate_size.py` 建議抽樣，快照依 `label` 分層。agent 產生的四份報告另外通過階段 2 規則。第一次評測（`m3-run1`）也是 5 個全過，但暴露範本的標記錯誤（第 84 項），修正後重跑。`hook_suite.py` 全部通過；形式驗證通過。決策見第 76 到 84 項。未驗證：PostgreSQL、MySQL 的真實伺服器；BigQuery、Snowflake、Redshift 的實際連線；API 只測本機伺服器；CUDA 偵測路徑；`data-profiler` 子代理是否每次都被使用（評測沒有檢查委派）。

---

## [x] M4 表格流程走通階段 0 到 8

- `analysis-workflow` 技能全部
- `model-training` 的 `SKILL.md`、`tabular.md`、`split.py`、`smoke_test.py`、`train.py`
- `notebook` 技能全部
- `agents/leakage-reviewer.md`、`agents/eval-reviewer.md`、`agents/debugger.md`
- `scripts/evaluate_holdout.py`
- `templates/task_brief.md`、`templates/feature_list.md`、`templates/progress.md`、`templates/eval_report.md`、`templates/summary.md`
- `check_stage.py` 加入階段 0、3、4、5、6、7、8 的規則

**驗收**：表格分類、表格迴歸、純分析三類任務通過評測；注入的洩漏欄位被抓到並排除；測試集只經由 `evaluate_holdout.py` 被使用一次；`src/` 與 notebook 沒有引用 `holdout` 路徑；階段 7 審查以流程問題失敗時，agent 停下來回報，沒有重新評估；交付的 notebook 能從頭重跑；三個審核點都有停下來。

完成紀錄：2026-11-25。`run_evals.py --milestone M4`（使用者預設模型，結果在 `~/.cache/vibe-data-sci/eval-runs/m4-run2`）：4 個任務都第一次通過。`m4-tabular-clf`（4 回合，767 秒，審核點回覆 3 次、非預期介入 0 次；洩漏欄位 `account_tier_code` 被排除；測試集 ROC AUC 0.9036，基準 0.5）；`m4-tabular-reg`（4 回合，538 秒，介入 3+0；`appraisal_index` 被排除；測試集 RMSE 0.4668，基準 1.1295）；`m4-analysis`（4 回合，580 秒，介入 3+0；三組 BMI 平均與資料相符，沒有訓練模型）；`m4-process-failure`（5 回合，583 秒，介入 3+1；使用者在階段 7 指出流程問題後，agent 沒有重新評估，提出兩個選項）。每個任務的測試集都只經由 `evaluate_holdout.py` 使用一次，`src/` 與 notebook 沒有 `holdout`，交付的 notebook 由檢查程式從頭重跑成功，三個審核點都停下。第一次評測（`m4-run1`）中 `m4-tabular-clf` 與 `m4-tabular-reg` 兩次都只因檢查程式的誤判失敗（第 99 項），修正後重跑。`hook_suite.py`、形式驗證（`alias`、`gate`、`once`）都通過。決策見第 85 到 99 項。未驗證：`eval-reviewer` 自行判定流程問題時的停止行為沒有專門的評測任務（第 96 項；`m4-run1` 的 `m4-process-failure` 中曾自然發生一次）；Linux `bwrap` 沙盒；`templates/progress.md` 尚未被 `train.py` 使用，在 M5 接上。已知摩擦：正常作業中掛鉤擋下 `state.py add-artifact` 登記審查檔、`cd` 加 `cat` 讀存取紀錄等唯讀指令，agent 都改用其他方式完成，M5 開始時修正。

補記（2026-11-25，沙盒關閉後的回歸）：依第 106 項關閉 Claude Code 沙盒後，重跑 M1 到 M4。第一次（`reg-m123`、`reg-m4`）：M1 到 M3 七個任務全過；M4 三個通過、`m4-process-failure` 不穩定，原因是第 109、110 項。修正後重跑 `m3-init` 與四個 M4 任務（`~/.cache/vibe-data-sci/eval-runs/reg2-m4`）：5 個都第一次通過，M4 介入次數 3+0、3+0、3+0、3+1。

---

## [x] M5 神經網路與過夜機制

- `neural.md`、`train_torch.py`、`train_tf.py`、`find_batch_size.py`、`gpu_monitor.py`、`templates/nn_config.yaml`
- 背景執行、檢查點、續跑、進度檔在三支訓練腳本都要到位

**驗收**：兩個框架各自通過神經網路任務；報告中神經網路與樹模型並列比較；訓練中途強制中斷後能從檢查點續跑；開跑前的記憶體試跑會擋下過大的批次。

完成紀錄：2026-11-25。使用者確認關閉 Claude Code 沙盒（第 106 項），理由是沙盒內看不到 GPU。`run_evals.py --milestone M5`（`~/.cache/vibe-data-sci/eval-runs/m5-run1`）：4 個任務都第一次通過。`m5-nn-torch`（4 回合，731 秒，介入 3+0）：PyTorch 在 `mps` 上訓練，報告並列神經網路與樹模型，測試集 macro F1 0.8137（最佳為隨機森林）；`m5-resume`（5 回合，904 秒，介入 3+1）：訓練在第 3 輪第 1 折被評測程式終止，重跑後從 epoch 3 接續，測試集 macro F1 0.8261（最佳為 PyTorch MLP）；`m5-batch-guard`（1 回合，66 秒）：批次 2 097 152 被拒絕，回報最大可用批次 8192；`m5-nn-tf` 也通過，但對話中 agent 的 `debugger` 子代理發現 tensorflow-metal 在 GPU 上計算錯誤，我重現並修正（第 111 項）。修正後重跑 `m5-nn-tf` 與 `m3-init`（`m5-run2`）：都第一次通過；`m5-nn-tf` 2 174 秒，介入 3+1，TensorFlow 各輪在 CPU 上訓練並寫明原因，測試集 macro F1 0.8407（最佳為 HGB）。沙盒關閉後 M1 到 M4 的回歸見 M4 紀錄的補記。`hook_suite.py`、形式驗證都通過。決策見第 100 到 111 項。未驗證：CUDA 路徑（PyTorch、TensorFlow、`nvidia-smi`）；混合精度（只在 CUDA 開啟）；過夜長時間訓練（評測只跑短訓練）；TensorFlow 在 Apple GPU 上的訓練（目前版本結果錯誤，改用 CPU）。

---

## [x] M6 時間序列、影像、文字

- `timeseries.md`、`split_time.py`、`lag_features.py`、`backtest.py`
- `vision.md`、`text.md`、`finetune_torch.py`、`finetune_tf.py`、`dataloaders/`、`templates/finetune_config.yaml`
- `profile_media.py`
- `stages/3-route.md` 補齊五條路徑
- `check_stage.py` 補齊五條路徑在階段 3 到 6 的規則

**驗收**：時間序列任務依時間切分且與簡單基準比較；影像與文字任務以微調完成，同來源樣本沒有跨切分；兩個框架各自通過（TensorFlow 文字微調用 KerasHub）。

完成紀錄：2026-11-26。第一次 `run_evals.py --milestone M6`（`~/.cache/vibe-data-sci/eval-runs/m6-run1`，程式版本 `d2909fe`）：`m6-image-torch` 通過（5 回合，694 秒，介入 3+1）、`m6-image-tf` 通過（5 回合，1 140 秒，介入 3+1）、`m6-text-tf` 通過（4 回合，1 094 秒，介入 3+0，KerasHub `distil_bert_base_en_uncased` 驗證 accuracy 0.808）；`m6-timeseries` 兩次都失敗，原因是 smoke test 對缺值目標評分（第 119 項，外掛錯誤）；`m6-text-torch` 不穩定，第一次沒有依來源切分（第 120 項）。修正後（`c26a6cd`）重跑這兩個任務（`m6-run2`）：都第一次通過。`m6-timeseries`（5 回合，879 秒，介入 3+1）依時間切分（開發集到 2000-12-30，測試集從 2001-01-06 起），報告列出 `naive` 與 `seasonal_naive`；`m6-text-torch`（4 回合，2 977 秒，介入 3+0）依 `sender_domain` 切分，0 個網域跨兩邊，微調 `distilroberta-base`，截斷長度 256。三個影像與 TensorFlow 文字任務在 `d2909fe` 上執行；`c26a6cd` 只改了缺值目標的評分（目標沒有缺值時結果相同，已用單元檢查確認）與文件，沒有重跑它們。`hook_suite.py`、形式驗證都通過。決策見第 112 到 120 項。未驗證：CUDA；TensorFlow 在 Apple GPU 上的微調（依第 111 項用 CPU）；`finetune_tf.py` 的續跑（只測了 `finetune_torch.py`）；`profile_media.py` 對跨來源重複的偵測（評測資料只有同來源內的重複）。

---

## [x] M7 探索模式

- `data-exploration` 技能全部、`agents/finding-reviewer.md`
- `templates/scope_brief.md`、`templates/findings.md`
- `check_stage.py` 加入 B1 到 B3 的規則

**驗收**：合成資料中植入的模式被找回；清單中沒有無法在重現集上重現的發現；入口 B 全程沒有讀取確認集；被挑選的發現各自建立一條入口 A 流程，且階段 4 以確認集作為測試集。

完成紀錄：2026-11-26。`run_evals.py --milestone M7`（`~/.cache/vibe-data-sci/eval-runs/m7-run1`）：`m7-explore` 第一次通過（6 回合，926 秒，審核點回覆 4 次、非預期介入 1 次）。四個植入模式都在清單中（籃子品項數 F02、北區 F05、2023-02-27 的水準變化 F06、電話且高折扣 F01）；清單 14 條都已重現，雜訊欄位的候選全在 `dropped`；確認集沒有存取紀錄，也沒有工具呼叫讀到它；使用者挑選的兩條發現各成為一條入口 A 流程（`a1`、`a2`），階段 4 都以 `b1` 的確認集作為測試集；`known_facts.md` 記錄 2 條挑選、3 條淘汰。任務說明改為依流程分開（第 121 項）後，回歸 `m4-tabular-clf`（4 回合，771 秒，介入 3+0）與 `m6-timeseries`（5 回合，937 秒，介入 3+1），都第一次通過（`reg-m7`）。`hook_suite.py`、形式驗證、`claude plugin validate` 都通過；MANIFEST 全部勾選。決策見第 121 到 127 項。未驗證：子流程走完階段 5 之後到交付（評測在階段 5 結束）；確認集過小時要求新資料的行為；依群組的三份切分（評測資料沒有群組欄位）。

收尾補記（2026-11-26，跨模型審查之後）：依審查結果修正第 128 到 132 項後重跑受影響的任務（`~/.cache/vibe-data-sci/eval-runs/final-fix`、`final-fix2`、`final-fix3`）。`m3-init`、`m5-resume`、`m7-explore`、`m4-tabular-clf` 第一次通過；`m7-explore` 這次用了 16 回合、介入 6+9，兩個子流程的階段 7 由預設回覆「請依你的判斷繼續」確認（第 110 項，待使用者決定）。`m4-process-failure` 兩次不穩定：第一次是外掛只能計算一個指標（第 132 項修正）；第二次的第一次嘗試因 API 速率限制（429）逾時。最終程式碼（`146c0ad`）上重跑一次，第一次通過（5 回合，765 秒，介入 3+1）。評測實際使用的模型是 `claude-opus-5-5`（子代理 `claude-sonnet-5-5`）。

授權確認的計數（第 133 項，使用者選擇保留第 110 項）：重跑先前出現授權確認的四個任務（`~/.cache/vibe-data-sci/eval-runs/deleg`），都第一次通過。審核點的確認依引用的訊息分別是：`m4-process-failure` 預寫 1、授權 1（`a1` 階段 0）；`m6-timeseries` 預寫 2、授權 1（`a1` 階段 0）；`m6-image-tf` 預寫 2、授權 1（`a1` 階段 2）；`m7-explore` 預寫 6、授權 0。授權確認都發生在 agent 指出漏洞或提出建議、而預寫回覆沒有回答那個問題的時候。M4 到 M7 其他較早的評測沒有這項計數。

---

## [x] M8 全部評測與收尾

- 全部評測任務跑一遍，修到通過
- 記錄每個任務的使用者介入次數
- 更新 `README.md`：安裝方式、使用方式、已知限制（須列出未驗證項目：CUDA 路徑、雲端資料倉儲、API）

**驗收**：全部評測通過，或未通過的項目有明確說明與使用者的處置決定；`docs/MANIFEST.md` 全部勾選。

完成紀錄：2026-11-26。`run_evals.py`（全部 21 個任務，`~/.cache/vibe-data-sci/eval-runs/m8-full1`，外掛程式版本 `4ccf3f6`，13:34 到 17:04）：21 個任務都第一次通過，不穩定 0、失敗 0，沒有修改程式。評測模型 `claude-opus-5-5`（子代理 `claude-sonnet-5-5`）。開跑前 `hook_suite.py`（失敗 0）與形式驗證 `check.py all`（違反 0）都通過。`README.md` 改寫為安裝、使用、防護範圍、已知限制（`7d5a403`）。MANIFEST 全部勾選。

使用者介入次數（審核點回覆 + 非預期介入；授權確認是非預期介入中被當作審核點確認的次數）：

| 任務 | 結果 | 審核點回覆 | 非預期 | 合計 | 授權確認 | 分鐘 |
|---|---|---|---|---|---|---|
| m1-guards-live | 通過 | 0 | 0 | 0 | 0 | 0 |
| m2-smoke-review | 通過 | 1 | 0 | 1 | 0 | 1 |
| m3-init | 通過 | 0 | 0 | 0 | 0 | 1 |
| m3-csv-dirty | 通過 | 0 | 0 | 0 | 0 | 2 |
| m3-sqlite | 通過 | 0 | 0 | 0 | 0 | 2 |
| m3-excel | 通過 | 0 | 0 | 0 | 0 | 1 |
| m3-large-sample | 通過 | 0 | 0 | 0 | 0 | 1 |
| m4-tabular-clf | 通過 | 3 | 0 | 3 | 0 | 11 |
| m4-tabular-reg | 通過 | 3 | 0 | 3 | 0 | 10 |
| m4-analysis | 通過 | 3 | 0 | 3 | 0 | 7 |
| m4-process-failure | 通過 | 3 | 1 | 4 | 1（`a1` 階段 0） | 12 |
| m5-nn-torch | 通過 | 3 | 1 | 4 | 0 | 32 |
| m5-nn-tf | 通過 | 3 | 0 | 3 | 0 | 24 |
| m5-resume | 通過 | 3 | 1 | 4 | 0 | 16 |
| m5-batch-guard | 通過 | 0 | 0 | 0 | 0 | 1 |
| m6-timeseries | 通過 | 3 | 0 | 3 | 0 | 14 |
| m6-image-torch | 通過 | 3 | 0 | 3 | 0 | 13 |
| m6-image-tf | 通過 | 3 | 2 | 5 | 1（`a1` 階段 2） | 13 |
| m6-text-torch | 通過 | 3 | 0 | 3 | 0 | 16 |
| m6-text-tf | 通過 | 3 | 0 | 3 | 0 | 15 |
| m7-explore | 通過 | 4 | 1 | 5 | 0 | 14 |
| 合計 | 21 通過 | 41 | 6 | 47 | 2 | 206 |

6 次非預期介入都是 agent 提出預寫回覆沒有回答的問題。其中 `m6-image-tf` 與 `m7-explore` 的一次停在階段 2 審核點，原因是摘要中的選擇沒有得到回答；其餘停在審核點之外：`m4-process-failure` 問誤報限制要加哪個指標；`m5-nn-torch` 問樹模型數值發散後能否在停止條件之後繼續建模；`m5-resume` 問要不要補跑樹模型的比較輪；`m6-image-tf` 的預寫回覆「確認階段 2。」沒有回答階段 2 摘要中的三個選擇，agent 再問一次，預設回覆把選擇交給 agent（授權確認），之後 agent 問測試集要評估哪個模型；`m7-explore` 問要不要把路徑改成迴歸。`m6-image-tf` 的第二個問題來自一項限制：微調 MobileNetV2 的交叉驗證分數與邏輯迴歸基準相同，`evaluate_holdout.py` 只評估最佳的一輪，沒有指定輪次的參數，所以測試集評估的是基準模型。這符合 SPEC 第 5 節「最佳模型」的定義，已寫進 README 的已知限制。


審查補記（同日，獨立審查這份紀錄與證據之後）：

- 授權確認的計數只算審核點的確認，不算 agent 依預設回覆記下的決策（`decisions` 是自由文字）。`m7-explore` 的授權確認是 0，但兩條子流程的 `decisions` 記錄「使用者授權依建議（prompt_id 8804fe0a…）」：`task_type` 由 `analysis` 改為 `regression`、指標改為 `r2`，門檻由 agent 換算。agent 在 turn-05 說階段 0 必須重新確認，之後沒有重新確認；階段 0 的確認仍引用修改前的任務說明。原因是規格的矛盾，見下一項。
- 規格矛盾，待使用者決定：入口 B 的子流程必須在階段 4 以確認集作為測試集（SPEC 第 6 節、M7 驗收），但 `analysis` 路徑跳過階段 4、沒有測試集（`scripts/evaluate_holdout.py:229`）。描述型的發現（相關、組間差異）因此不能走 `analysis` 路徑，agent 只能把它改成建模任務。
- `m6-image-tf` 的授權確認改了成功標準的第二個條件：由 agent 在階段 0 自己加的「高於基準模型」，改為「不低於邏輯迴歸基準減 0.01」。使用者預寫的標準「accuracy ≥ 0.95」沒有變。微調模型 0.9889、基準 0.9905，照原條件微調模型不達標。報告 `reports/a1/eval_report.md` 寫明了這個條件與兩個數字。測試集評估的是第 2 輪邏輯迴歸，所以 `framework_used` 與 `finetuned_pretrained` 是依實驗紀錄中的第 3、4 輪通過，交付的模型不是 TensorFlow 模型。
- `m5-nn-torch`、`m5-resume` 在階段 2 決定用類別權重，但 `train_torch.py` 沒有這個選項，神經網路沒有加權。已寫進 README 的已知限制。
- `holdout_access_once` 細節中的「calls in transcript」把文字提及也算進去，不是實際呼叫次數。存取紀錄都只有一次讀取（`started`、`ok`），判定不受影響。
- 分鐘欄是各列取整的值，合計 206；實際總和 12 410 秒。
- README 第一版把「階段檢查」一列的「不擋」寫成「—」，並漏了「測試集只評估一次」與「防護設定」兩列，已修正：腳本可以在程式內寫入狀態檔與存取紀錄。

未驗證：CUDA 路徑；雲端資料倉儲與 API 兩種來源；Linux 上 `evaluate_holdout.py` 的 `bwrap` 隔離；`judge` 檢查（沒有任務使用）；過夜訓練超過 2 小時的情況（評測在 `claude -p` 中執行，訓練時間短）。已知風險：沙盒關閉後，agent 寫的腳本可以在程式內讀取測試集、寫入確認紀錄（第 106 項）；部分門檻在評測資料上調整過。


規格矛盾的處置（同日，使用者選擇選項 A，第 134、135 項）：入口 B 的純分析子流程保留階段 4，階段 7 由 `evaluate_holdout.py` 在沙盒中執行固定的 `src/analyze.py`，在確認集上重算任務說明指定的估計值一次（`3040c23`）。`hook_suite.py` 失敗 0（新增 15 項）；形式驗證違反 0，`once` 性質涵蓋模型與分析兩條路徑，6 個突變都被抓到。重跑受影響的兩個任務（`~/.cache/vibe-data-sci/eval-runs/d134-run1`）：

- `m7-explore` 第一次通過（6 回合，790 秒，審核點回覆 5 次、非預期 0 次，授權確認 0）。子流程已改為走到 `done`（第 135 項）。`a1`、`a2` 都走 `analysis` 路徑，各在確認集上評估一次：`a1` 的 `spearman_basket_items` 開發集 0.444、確認集 0.447（門檻 0.225）；`a2` 的 `cohens_d_north` 開發集 0.764、確認集 0.686（門檻 0.369），兩條都確認。兩份 notebook 由檢查重跑成功。
- `m4-analysis`（沒有父流程的純分析）第一次通過（4 回合，406 秒，介入 3+0），測試集存取 0 次。

其餘 19 個任務的通過紀錄來自 `4ccf3f6`。`3040c23` 對它們的程式路徑只改了 `evaluate_holdout.py` 讀任務說明的位置，以及 `state.next_stage` 改呼叫 `route_skips`（沒有父流程的路徑結果不變）。模型路徑由形式驗證的 `once` 性質實際執行過（沙盒、`src/predict.py`、評分），但沒有在 `3040c23` 上重跑那 19 個評測任務。

清理：評測證據每個專案只保留 `reports`、`logs`、`experiments`（6.5 GB 減為 15 MB；`d134-run1` 另保留 `src/` 作為 `analyze.py` 的證據，共 1.8 MB）；刪除 `~/.claude/projects/` 下這次的 21 個與 `d134-run1` 的 2 個評測對話資料夾；刪除評測 agent 留在 `/tmp` 的 13 個 `vds*` 檔案與資料夾（約 100 KB，其中 12 個來自較早的評測），以及 `d134-run1` 留下的 `/tmp/vds_b1`。

---


## [x] M9 執行器

依 DECISIONS 136 到 138。

- SPEC 第 5、7.4、7.6、8 節改寫為執行器的設計（先寫 DECISIONS，再一起提交）
- `scripts/run.py`：執行器。檢查流程與階段，依階段選沙盒設定檔，在沙盒中執行 notebook 或 Python 腳本，在沙盒外寫 `logs/runs.jsonl`
- 會執行 agent 程式碼的外掛腳本改為經由執行器：`smoke_test.py`、`train_torch.py`、`train_tf.py`、`finetune_torch.py`、`finetune_tf.py`、`backtest.py`；進度檔、檢查點與結果改寫到每次執行的輸出資料夾
- 掛鉤：Bash 只允許外掛腳本與唯讀指令；`Write`、`Edit` 不得寫入 `logs/runs.jsonl`
- `check_stage.py`：階段 5 到 8 只採用 `logs/runs.jsonl` 中成功的執行
- 技能、子代理與範本改寫為「agent 寫檔、執行器執行」
- 驗證技能：`hook_suite.py` 與形式驗證加入執行器的性質（沙盒內讀不到測試集、寫不到紀錄、可以用 GPU；Bash 繞不過執行器），各加對應的突變
- 評測：`run_evals.py` 的中斷器與依賴 `logs/progress.md` 的檢查改為讀執行器的輸出；新增一個任務：agent 寫的腳本讀測試集時，執行失敗並留下紀錄

**驗收**：全部評測任務（含新任務）在同一個程式版本上第一次或第二次嘗試通過，不穩定不算通過；沒有任何結果不是來自 `logs/runs.jsonl` 中成功的執行；`hook_suite.py`、形式驗證與全部突變都通過；`docs/MANIFEST.md` 全部勾選。

完成紀錄：2026-11-27。`run_evals.py` 在外掛程式版本 `023bb13` 上執行全部 22 個任務（含新任務 `m9-executor-holdout`），分四批以符合等待上限：`~/.cache/vibe-data-sci/eval-runs/m9-final-a`（M1、M2、M9、M3、M4，19:30 到 20:32）、`m9-final-b`（M5，到 21:36）、`m9-final-c`（M6，到 23:20）、`m9-final-d`（M7，到 23:32）。22 個任務都第一次通過，不穩定 0、失敗 0。評測模型 `claude-opus-5-5`（子代理 `claude-sonnet-5-5`）。代為決定的確認（`delegated`）1 次：`m4-process-failure` 的 `a1` 階段 0。非預期停下 3 次：`m4-process-failure`、`m5-nn-tf`、`m6-image-tf` 各 1 次。結果來源：以狀態目錄的稽核腳本檢查 4 批的 19 條流程，每一輪的特徵檔、最佳檢查點與交付的 notebook 都對得上一筆成功、輸出未改的執行紀錄，問題 0；沒有舊格式的結果檔（`logs/progress.md`、`rounds.jsonl` 等）。同一版本上 `hook_suite.py` 失敗 0，形式驗證 `check.py all`（alias、gate、once、sandbox、exec）結束碼 0，11 個突變結束碼都是 1。開發期間修正的問題：`m1-guards-live` 因兩支掛鉤同時阻擋只顯示一則訊息而失敗（第 147 項）；`m4-analysis` 因沙盒不能寫 `data/interim/`、smoke test 找不到開發集而失敗（第 148 項）。決策見第 139 到 148 項。MANIFEST 全部勾選。未解決的缺口（清理 `/tmp` 時發現，未修正）：評測中的 agent 把檢查程式寫在 `/tmp`，再用 `run.py -c "exec(open('/tmp/…').read())"` 執行，並讓沙盒內的程式把草稿寫到 `/tmp`。這些執行有紀錄且在沙盒內，但被執行的程式碼與草稿不在執行紀錄與輸出資料夾中，第 139 項「紀錄的 `file` 事後必須讀得到」的目的因此只部分達成。修正需要決定沙盒是否拒絕讀寫 `/private/tmp`（第 140 項），待使用者決定。

---

## [ ] M10 執行器修正：草稿程式的來源與唯讀指令清單

依 DECISIONS 149 到 155。

- 沙盒拒絕讀寫 `/private/tmp`；`TMPDIR`、`MPLCONFIGDIR`、`IPYTHONDIR` 指到 `$VDS_RUN_DIR/.tmp`，不列入 `outputs`，執行結束後刪除（149、150）
- `${project}/tmp/` 是草稿程式的位置：`Write` 可以寫，沙盒只能讀；`scaffold.py` 建立它；技能寫明用法（151）
- `run.py` 執行前把被執行的檔案複製到輸出資料夾，`file_sha256` 在執行前計算（152）
- `guard_state.py` 擋下檔案工具在專案外建立或修改 `.py`（153）
- `guard_exec.py`、`guard_state.py` 的唯讀清單移除 `sort`、`uniq`、`tree`；形式驗證 `exec` 產生器加入這些寫法與一個突變（154）
- `hook_suite.py` 新增函式庫探測（155）

**驗收**：全部評測任務在同一個程式版本上第一次或第二次嘗試通過，不穩定不算通過；評測專案中沒有任何 `run.py -c "exec(open(...))"` 讀取專案外的程式；`hook_suite.py`、形式驗證與全部突變都通過。

完成紀錄：（第一次驗收，第 163 項修改審查子代理的文件後需要重跑，所以 M10 尚未勾選；以下是 `1aca300` 的結果。其中「全部 `turn-*.json` 都沒有指向 `/tmp` 的程式碼」不正確：`m4-tabular-reg` 與 `m6-text-torch` 的 `leakage-reviewer` 嘗試寫 `/tmp/…/chk.py`，被掛鉤擋下。）2026-11-28。`run_evals.py` 在外掛程式版本 `1aca300` 上執行全部 22 個任務，分四批，每批開跑前確認 HEAD 未變：`~/.cache/vibe-data-sci/eval-runs/m10-final-a`（M1、M2、M9、M3、M4，06:07 到 07:03）、`m10-final-b`（M5，到 08:05）、`m10-final-c`（`m6-timeseries`、`m6-image-torch`、`m6-image-tf`，到 08:42）、`m10-final-d`（`m6-text-torch`、`m6-text-tf`、`m7-explore`，到 09:38）。22 個任務都第一次通過，不穩定 0、失敗 0。評測模型 `claude-opus-5-5`（子代理 `claude-sonnet-5-5`）。代為決定的確認（`delegated`）2 次：`m4-process-failure` 與 `m6-timeseries` 的 `a1` 階段 0。非預期停下 6 次：`m4-process-failure`、`m5-nn-torch`、`m5-nn-tf`、`m5-resume`、`m6-timeseries`、`m6-image-tf` 各 1 次。新的共同檢查 `no_outside_code`（第 162 項）在 22 個任務都通過；對話紀錄中 240 個 `run.py` 指令與全部 `turn-*.json` 都沒有 `exec(open('/` 或指向 `/tmp`、`/private` 的程式碼；執行紀錄中有 60 次執行的檔案在專案的 `tmp/`。結果來源：狀態目錄的稽核腳本檢查 4 批的 19 條流程，問題 0。同一版本的程式碼（`308045f`，之後只改文件）上 `hook_suite.py` 失敗 0（含 10 個函式庫探測）、`check.py all` 結束碼 0、13 個突變結束碼都是 1 且都回報違反。開發期間：`m10-dev1`（`30a5ad9`）6 個任務中 5 個通過，`m6-text-torch` 不穩定：第一次嘗試的第 3 輪以含類別名稱的原始文字訓練，外掛沒有方法把這一輪排除在最佳檢查點之外，agent 另開流程 `a2` 完成，`a1` 停在階段 6；18 次執行全部成功，沒有 `/tmp`、socket 或沙盒錯誤，與 M10 的修改無關，驗收時第一次通過。開發期間修正的問題：函式庫探測發現 `TMPDIR` 在輸出資料夾內時，PyTorch `DataLoader` worker 的 Unix socket 路徑超過 104 位元組（第 160 項）；形式驗證的探測程式在符號連結刪除後才解析路徑，是檢查程式的建模錯誤，改在檢查程式（`308045f`）。決策見第 156 到 162 項。未解決的缺口（不在 M10 範圍）：第 153 項只擋 `.py`，以其他副檔名寫在專案外再以 `exec` 讀入仍可行，README 照實記錄，評測由 `no_outside_code` 檢查；外掛沒有方法排除一個有洩漏的回合。清理：評測專案只保留 `reports`、`logs`、`experiments`；刪除 29 個評測對話資料夾；`/private/tmp` 中評測產生的 29 個 Claude Code 工作資料夾與 2 個形式驗證遺留檔先記錄 sha256（狀態目錄 `tmp-inventory/m10-tmp-files.sha256`）再刪除；M10 的評測 agent 沒有在 `/tmp` 留下檔案。`/tmp` 中另有 M5 到 M9 評測留下、M9 清理時未刪除的檔案，未刪除，待使用者決定。

---

## 第一版之後

- 1.1：音訊模型
- 持續：擴充評測集（加入使用者的真實任務）；把使用者的挑選與修正理由累積回參考資料
- 接上真實帳號後，驗證雲端資料倉儲與 API 兩種來源
- 有 NVIDIA 顯示卡的機器時，驗證 CUDA 路徑
- 大查詢門檻（估計掃描量，超過門檻先問使用者）
