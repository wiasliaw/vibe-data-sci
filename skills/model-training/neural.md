# Neural networks (PyTorch and TensorFlow)

Multilayer perceptrons on tabular data. The two frameworks share the same interface, config file, checkpoints and record format:

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train_torch.py --round <N> --config experiments/<flow>/nn_round_<N>.yaml --change "<what changed>"
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/train_tf.py   --round <N> --config experiments/<flow>/nn_round_<N>.yaml --change "<what changed>"
```

Copy the config file from `${CLAUDE_PLUGIN_ROOT}/templates/nn_config.yaml`, and change only one value per round.

## Comparison with tree models

- A neural network cannot be round 1; round 1 is a `train.py` baseline.
- At least one round must be a tree model (`train.py --model hgb`), and the neural network uses the same K folds. The evaluation report compares the two in the same table on the same metric (SPEC 8). Reason: on tabular data, neural networks often fail to beat gradient boosted trees, so a report of the neural network alone misleads.
- State truthfully in the conclusion which one is better.

## Before the run

1. The smoke test passed (`smoke_test.py` through the executor).
2. Memory trial:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/find_batch_size.py --framework torch --flow <flow> --config <config file>
   ```

   It first compares an estimate (weights, gradients, Adam state plus the activations of one batch) with the `memory_fraction` of the device memory, and does not run when the estimate is over it; only when it is not over does it really run one forward and backward step. It returns `requested_fits` and `max_batch`. Reason: when the unified memory of Apple Silicon is not enough, the usual result is not an error but swapping, and the whole machine slows down. The training scripts repeat the check when they start; when the batch does not fit, they refuse and report the largest batch that fits.

## Device and mixed precision

- `device: auto` reads the backend from `project_profile.md`: PyTorch uses `mps`, `cuda` or `cpu`; TensorFlow uses the GPU (`metal` or `cuda`) or the CPU. The CUDA path is implemented but not verified on real hardware.
- Before TensorFlow uses the GPU, `train_tf.py` first compares the `predict()` results of the same model on the CPU and the GPU; when they differ, it switches to the CPU and writes this in the experiment record. Reason: tensorflow 2.19.1 with tensorflow-metal 1.2.0 gives wrong results in graph mode (measured maximum difference about 2.5, DECISIONS 111), and the accuracy of a model trained on the GPU dropped from 0.75 to 0.51. The report must state that TensorFlow trained on the CPU (SPEC 11).
- `mixed_precision: auto` turns mixed precision on only on CUDA. It is off by default on MPS, because the numerical stability of float16 on MPS varies by operation; to turn it on, set `true` and compare the results.
- Early stopping: each fold splits off `val_fraction` of its training rows as an inner validation set, and stops after `patience` epochs with no improvement.
- At the end, the model is retrained on the whole development set for the median of the best epochs of the folds.

## Checkpoints, resume, progress

- A checkpoint is saved every epoch (`checkpoints/<flow>/round_<N>/fold_<k>/`); the last two epochs and the best one are kept.
- After an interruption (the process was killed, the conversation ended unexpectedly, an out-of-memory error), rerun **exactly the same** command: finished folds are skipped, and an unfinished fold continues from its last epoch. The script refuses when the config differs, because the resumed result must come from the same config. The `resumed` field of the experiment record records the epoch it resumed from.
- `progress.md` in the run folder of that run gets one line per epoch, with the GPU usage (`gpu_monitor.py`).
- When training takes more than a few minutes, run it with background Bash, and during the run use `/loop` to read that `progress.md` at intervals.

## How to write `src/predict.py`

The model file is joblib; `model` is a `TorchTabularModel` or a `KerasTabularModel`, with `predict()`, `predict_proba()` and `classes_`. Before loading, add the folder of the plugin scripts to `sys.path`, otherwise joblib cannot find the class:

```python
import sys
sys.path.insert(0, "${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts")
m = joblib.load(args.model)
```

Prediction always runs on the CPU, so the evaluation result does not depend on the GPU backend (for the TensorFlow reason, see DECISIONS 111).
