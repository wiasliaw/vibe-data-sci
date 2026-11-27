# 神經網路（PyTorch 與 TensorFlow）

表格資料上的多層感知器。兩個框架的介面、設定檔、檢查點與紀錄格式相同：

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train_torch.py --round <N> --config experiments/<流程>/nn_round_<N>.yaml --change "<改了什麼>"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train_tf.py   --round <N> --config experiments/<流程>/nn_round_<N>.yaml --change "<改了什麼>"
```

設定檔從 `${CLAUDE_PLUGIN_ROOT}/templates/nn_config.yaml` 複製，每輪只改一個值。

## 與樹模型比較

- 神經網路不能是第 1 輪；第 1 輪是 `train.py` 的基準。
- 至少要有一輪樹模型（`train.py --model hgb`），神經網路用同樣的 K 折，評估報告把兩者放在同一張表、同一指標上比較（SPEC 8）。理由：表格資料上神經網路常常贏不了梯度提升樹，只報神經網路會誤導。
- 結論如實寫哪個比較好。

## 開跑前

1. smoke test 通過（經由執行器的 `smoke_test.py`）。
2. 記憶體試跑：

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/find_batch_size.py --framework torch --flow <流程> --config <設定檔>
   ```

   它先用估計值（權重、梯度、Adam 狀態加一個批次的激活值）與裝置記憶體的 `memory_fraction` 比較，超過就不實跑；沒超過才真的跑一步前向與反向。回傳 `requested_fits` 與 `max_batch`。理由：Apple Silicon 的統一記憶體不夠時，常常不是報錯而是開始換頁，整台機器變慢。訓練腳本開跑時會再做一次，批次放不下就拒絕，並回報可用的最大批次。

## 裝置與混合精度

- `device: auto` 讀 `project_profile.md` 的後端：PyTorch 用 `mps`、`cuda` 或 `cpu`；TensorFlow 用 GPU（`metal` 或 `cuda`）或 CPU。CUDA 路徑有實作，未經實機驗證。
- TensorFlow 用 GPU 之前，`train_tf.py` 先比較同一個模型在 CPU 與 GPU 上的 `predict()` 結果；不一致就改用 CPU，並在實驗紀錄寫明。理由：tensorflow 2.19.1 加 tensorflow-metal 1.2.0 在圖模式下的結果是錯的（實測最大差約 2.5，DECISIONS 111），在 GPU 上訓練的模型準確率從 0.75 降到 0.51。報告中要標明 TensorFlow 在 CPU 上訓練（SPEC 11）。
- `mixed_precision: auto` 只在 CUDA 開啟。MPS 上預設關閉，理由是 float16 在 MPS 上的數值穩定性因運算而異；要開時設 `true` 並比較結果。
- 早停：每折從訓練列中再切 `val_fraction` 當內部驗證集，`patience` 個 epoch 沒有改善就停。
- 最後用全部開發集重新訓練，epoch 數是各折最佳 epoch 的中位數。

## 檢查點、續跑、進度

- 每個 epoch 存一次檢查點（`checkpoints/<流程>/round_<N>/fold_<k>/`），保留最近兩個 epoch 與最佳的一個。
- 中斷後（程序被終止、對話意外結束、記憶體錯誤）用**完全相同**的指令重跑：已完成的折跳過，未完成的折從最後一個 epoch 接續。設定不同時腳本會拒絕，理由是續跑的結果必須來自同一個設定。實驗紀錄的 `resumed` 欄記錄從哪個 epoch 接續。
- 該次執行輸出資料夾的 `progress.md` 每個 epoch 一行，含 GPU 使用量（`gpu_monitor.py`）。
- 訓練超過幾分鐘就用背景 Bash 執行，期間用 `/loop` 定期讀那個 `progress.md`。

## `src/predict.py` 的寫法

模型檔是 joblib，`model` 是 `TorchTabularModel` 或 `KerasTabularModel`，有 `predict()`、`predict_proba()`、`classes_`。載入前要把外掛腳本的資料夾加入 `sys.path`，否則 joblib 找不到類別：

```python
import sys
sys.path.insert(0, "${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts")
m = joblib.load(args.model)
```

預測固定在 CPU 上執行，所以評估結果不依賴 GPU 後端（TensorFlow 的原因見 DECISIONS 111）。
