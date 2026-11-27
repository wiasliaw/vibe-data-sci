---
name: model-training
description: Train and compare models for a vibe-data-sci flow in stage 6 - baselines first, cross-validated rounds that change one thing at a time, checkpoints and resume, a progress file, stop conditions, and long runs in the background. Also splits and seals the test set in stage 4 and runs the smoke test before any full run. Use for any training, splitting, or memory-trial question in a vibe-data-sci project.
---

# 模型訓練

共用規則適用所有模型類型。依路徑讀附檔：表格樹模型 `tabular.md`；神經網路 `neural.md`；時間序列 `timeseries.md`；影像 `vision.md`；文字 `text.md`。

腳本在 `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/`，用 `project_profile.md` 的專案直譯器 `<py>` 執行。`smoke_test.py`、`train.py`、`train_torch.py`、`train_tf.py`、`finetune_torch.py`、`finetune_tf.py`、`backtest.py` 只能經由執行器：`<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> <腳本> [參數…]`（DECISIONS 136、141）。`split.py`、`split_time.py`、`find_batch_size.py`、`lag_features.py`、`gpu_monitor.py` 照舊直接執行。

## 共用規則與理由

- **切分一次**（階段 4，`split.py`）：測試集封存後，訓練、選模型、調參數都只用開發集。理由：用測試集做選擇，測試分數就不再是未見資料上的分數。
- **基準先行**：第 1 輪是 `dummy`、`logreg`、`ridge` 或 `linear`。理由：沒有基準就無法判斷複雜模型是否真的有用。
- **每輪只改一件事**，`--change` 寫明改了什麼。理由：一次改兩件事，無法知道是哪一件造成差異。
- **防洩漏**：所有擬合參數的轉換只在 `src/pipeline.py fit` 中、只用開發集擬合；交叉驗證時若特徵擬合依賴目標（例如目標編碼），要在每折內擬合。
- **固定種子**：`--seed` 預設 0，寫進實驗紀錄。
- **停止條件**：達到成功標準、連續兩輪沒有改善、到達 `max_rounds`（預設 10）。訓練腳本每輪後在該次執行輸出資料夾的 `status.json` 回報；任一成立就停止建模。
- **smoke test 先行**：`smoke_test.py` 沒通過或 `src/` 之後有修改，`train.py` 拒絕正式訓練。理由：在全量資料上除錯很浪費時間（DECISIONS 14）。
- **失敗處理**：同一錯誤最多重試 3 次。訓練失敗時把錯誤訊息與該次執行的輸出資料夾交給 `debugger` 子代理，它回傳原因與建議修正；不得用放寬檢查的方式解決。

## 實驗紀錄

訓練腳本每輪在該次執行的輸出資料夾寫 `round.json`：輪次、模型、框架、參數、改變、交叉驗證分數（平均、標準差、每折）、是否基準、檢查點路徑。只有成功的執行算一輪；`run.py --flow <流程> --show` 列出所有有效的回合（DECISIONS 142）。輸出資料夾不能手動修改。

## 過夜與長時間訓練

- 先跑 smoke test；神經網路另用 `find_batch_size.py` 試跑一個批次確認記憶體。
- 長時間訓練用背景 Bash（`run_in_background: true`）執行 `run.py`，不阻塞對話。執行器第一行印出輸出資料夾；訓練期間用 `/loop` 定期讀那裡的 `progress.md`，判斷繼續、提前停止或處理錯誤；背景程序結束時的通知也會喚醒你。
- 檢查點：`train.py` 每完成一折存一次（`checkpoints/<流程>/round_<N>/fold_<k>.json`）；`train_torch.py` 與 `train_tf.py` 每個 epoch 存一次。中斷後用完全相同的參數重跑同一輪，已完成的部分會跳過。被中斷的執行 `exit_code` 不是 0，不算一輪。
- GPU 使用量：神經網路訓練每個 epoch 寫進 `progress.md`；`gpu_monitor.py --once` 只印出目前的取樣。
- 對話必須在訓練期間保持開啟：喚醒靠背景 Bash 的結束通知與 `/loop`，兩者都需要對話存在。不得在 `claude -p` 中執行過夜訓練（DECISIONS 55）。
