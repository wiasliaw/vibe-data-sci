# 影像：微調預訓練模型

路徑 `image`。只微調預訓練模型，不從零設計架構（DECISIONS 7）。

## 資料

- 快照是影像清單（路徑、標籤、來源）；影像檔留在原處，微調設定的 `image_root` 指向它們。
- 階段 2 除了 `profile.py` 之外，跑 `profile_media.py --kind image`：尺寸、無法開啟的檔案、類別比例、每個來源的筆數、重複影像（同來源內與跨來源）。
- 同一來源（拍攝者、病人、批次）的影像很像。資料有來源欄位時，任務說明的 `group_column` 必須設成它，階段 4 用 `split.py --method group`，同一來源不能跨切分。跨來源的重複影像要在切分前移除。理由：否則測試分數衡量的是「認得同一批照片」。

## 預訓練模型的選擇

| 框架 | `model` | 說明 |
|---|---|---|
| PyTorch | `resnet18`、`mobilenet_v3_small`、`efficientnet_b0` | torchvision 的 ImageNet 權重 |
| TensorFlow | `mobilenet_v2`、`efficientnet_b0`、`resnet50` | keras.applications 的 ImageNet 權重 |

小資料或小影像先用最小的模型；`image_size` 依影像原始尺寸選，原圖很小時不必放大到 224。

## 微調

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/finetune_torch.py --round <N> --config experiments/<流程>/ft_round_<N>.yaml --change "..."
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <流程> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/finetune_tf.py   --round <N> --config experiments/<流程>/ft_round_<N>.yaml --change "..."
```

- 設定從 `templates/finetune_config.yaml` 複製，`modality: image`。
- 第 1 輪是 `train.py --model dummy`（多數類別基準）。
- 資料增強（`augment: true`）：隨機水平翻轉與小幅裁切，只用在訓練。翻轉會改變意義的資料（文字影像、方向重要的醫學影像）要關掉。
- 先凍結骨幹訓練新的分類頭 `freeze_backbone_epochs` 個 epoch，再全部微調。
- 驗證：從開發集再切 `val_fraction`，切分依群組時驗證集也依群組。
- TensorFlow 在目前的 Apple Silicon 環境用 CPU 訓練（DECISIONS 111），報告要標明。

## `src/pipeline.py` 與 `src/predict.py`

管線只需要整理清單（去除壞檔、統一標籤），特徵檔保留路徑欄與目標欄。`predict.py` 載入模型後呼叫 `model.predict(X)`，`X` 含路徑欄；載入前把 `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts` 加入 `sys.path`。
