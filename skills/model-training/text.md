# Long text: fine-tune a pretrained model

Route `text`. Only fine-tune pretrained models (DECISIONS 7).

## Data

- In stage 2, run `profile_media.py --kind text`: word count distribution, blank texts, class shares, rows per group, duplicate texts.
- Texts from the same source (author, domain, thread) often have a fixed format or signature, which makes the model learn the source instead of the content. When the data has a source column, `group_column` in the task brief must be set to it, and the split is by group; split at random only after you confirm that there is no source column, and write this in the constraints section of the task brief.
- When the text contains the answer (for example a title or label words), it is leakage: remove it in the pipeline and record it.

## Choice of pretrained model

| Framework | `model` | Notes |
|---|---|---|
| PyTorch | Hugging Face model ID, for example `google/bert_uncased_L-2_H-128_A-2` (small), `distilbert-base-uncased` | `AutoModelForSequenceClassification` from Transformers |
| TensorFlow | KerasHub preset, for example `bert_tiny_en_uncased`, `distil_bert_base_en_uncased` | Transformers v5 no longer has TensorFlow (DECISIONS 37) |

## Length and truncation

- Choose `max_length` from the length distribution of `profile_media.py`, and state the truncation length and the share of truncated texts in the experiment record and in the report (`finetune_torch.py` computes `share_truncated`). Reason: the model cannot see the truncated content, so when the share is high, the conclusion must be weaker.
- The key content of a long text is often at the start; when you need the end, join the start and the end in the pipeline, and record how.

## Fine-tuning

The same commands as in `vision.md`; the config uses `modality: text`, `text_column`, `max_length`. Round 1 is `train.py --model dummy`. PyTorch trains on MPS; TensorFlow uses the CPU for now (DECISIONS 111).

## `src/predict.py`

The feature file keeps the text column and the target column; `predict.py` calls `model.predict(X)`, where `X` contains the text column; before loading, add `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts` to `sys.path`.
