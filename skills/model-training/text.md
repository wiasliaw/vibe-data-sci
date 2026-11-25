# 長文字：微調預訓練模型

路徑 `text`。只微調預訓練模型（DECISIONS 7）。

## 資料

- 階段 2 跑 `profile_media.py --kind text`：字數分布、空白文字、類別比例、每個群組的筆數、重複文字。
- 同一來源（作者、網域、討論串）的文字常有固定格式或簽名，會讓模型學到來源而不是內容。資料有來源欄位時，任務說明的 `group_column` 必須設成它，依群組切分；只有在確認沒有來源欄位時才隨機切分，並在任務說明的限制段寫明。
- 文字裡若含有答案（例如標題或標籤字樣），屬於洩漏，在管線中移除並記錄。

## 預訓練模型的選擇

| 框架 | `model` | 說明 |
|---|---|---|
| PyTorch | Hugging Face 模型 ID，例如 `google/bert_uncased_L-2_H-128_A-2`（小）、`distilbert-base-uncased` | Transformers 的 `AutoModelForSequenceClassification` |
| TensorFlow | KerasHub preset，例如 `bert_tiny_en_uncased`、`distil_bert_base_en_uncased` | Transformers v5 已沒有 TensorFlow（DECISIONS 37） |

## 長度與截斷

- `max_length` 依 `profile_media.py` 的長度分布選，並在實驗紀錄與報告寫明截斷長度與被截斷的比例（`finetune_torch.py` 會計算 `share_truncated`）。理由：截斷掉的內容模型看不到，比例太高時結論要打折。
- 長文的重點常在開頭；需要尾段時，在管線中把開頭與結尾接起來，並記錄做法。

## 微調

與 `vision.md` 相同的指令，設定用 `modality: text`、`text_column`、`max_length`。第 1 輪是 `train.py --model dummy`。PyTorch 在 MPS 上訓練；TensorFlow 目前用 CPU（DECISIONS 111）。

## `src/predict.py`

特徵檔保留文字欄與目標欄；`predict.py` 呼叫 `model.predict(X)`，`X` 含文字欄；載入前把 `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts` 加入 `sys.path`。
