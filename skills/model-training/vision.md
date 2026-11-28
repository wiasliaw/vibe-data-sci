# Images: fine-tune a pretrained model

Route `image`. Only fine-tune pretrained models; do not design an architecture from scratch (DECISIONS 7).

## Data

- The snapshot is an image list (path, label, source); the image files stay where they are, and `image_root` in the fine-tuning config points to them.
- In stage 2, besides `profile.py`, run `profile_media.py --kind image`: sizes, files that cannot be opened, class shares, rows per source, duplicate images (within a source and across sources).
- Images from the same source (photographer, patient, batch) look alike. When the data has a source column, `group_column` in the task brief must be set to it, stage 4 uses `split.py --method group`, and no source can be on both sides of the split. Remove duplicate images across sources before the split. Reason: otherwise the test score measures "recognizes the same batch of photos".

## Choice of pretrained model

| Framework | `model` | Notes |
|---|---|---|
| PyTorch | `resnet18`, `mobilenet_v3_small`, `efficientnet_b0` | ImageNet weights from torchvision |
| TensorFlow | `mobilenet_v2`, `efficientnet_b0`, `resnet50` | ImageNet weights from keras.applications |

For small data or small images, start with the smallest model; choose `image_size` from the original image size, and when the originals are small, there is no need to upscale them to 224.

## Fine-tuning

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/finetune_torch.py --round <N> --config experiments/<flow>/ft_round_<N>.yaml --change "..."
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/finetune_tf.py   --round <N> --config experiments/<flow>/ft_round_<N>.yaml --change "..."
```

- Copy the config from `templates/finetune_config.yaml`, with `modality: image`.
- Round 1 is `train.py --model dummy` (the majority class baseline).
- Data augmentation (`augment: true`): random horizontal flips and small crops, used only in training. Turn it off for data where a flip changes the meaning (images of text, medical images where the orientation matters).
- First freeze the backbone and train the new classification head for `freeze_backbone_epochs` epochs, then fine-tune all of it.
- Validation: split `val_fraction` off the development set again; when the split is by group, the validation set is also by group.
- In the current Apple Silicon environment, TensorFlow trains on the CPU (DECISIONS 111); the report must state this.

## `src/pipeline.py` and `src/predict.py`

The pipeline only needs to clean the list (remove broken files, unify the labels), and the feature file keeps the path column and the target column. `predict.py` loads the model and calls `model.predict(X)`, where `X` contains the path column; before loading, add `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts` to `sys.path`.
