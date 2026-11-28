---
name: model-training
description: Train and compare models for a vibe-data-sci flow in stage 6 - baselines first, cross-validated rounds that change one thing at a time, checkpoints and resume, a progress file, stop conditions, and long runs in the background. Also splits and seals the test set in stage 4 and runs the smoke test before any full run. Use for any training, splitting, or memory-trial question in a vibe-data-sci project.
---

# Model training

The shared rules apply to every model type. Read the companion file for the route: tabular tree models `tabular.md`; neural networks `neural.md`; time series `timeseries.md`; images `vision.md`; text `text.md`.

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

The scripts are in `${CLAUDE_PLUGIN_ROOT}/skills/model-training/scripts/`. Run them with the project interpreter `<py>` from `project_profile.md`. `smoke_test.py`, `train.py`, `train_torch.py`, `train_tf.py`, `finetune_torch.py`, `finetune_tf.py` and `backtest.py` run only through the executor: `<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> <script> [args…]` (DECISIONS 136, 141). `split.py`, `split_time.py`, `find_batch_size.py`, `lag_features.py` and `gpu_monitor.py` still run directly.

## Shared rules and reasons

- **Split once** (stage 4, `split.py`): after the test set is sealed, training, model selection and tuning use only the development set. Reason: once you use the test set to choose, the test score is no longer a score on unseen data.
- **Baseline first**: round 1 is `dummy`, `logreg`, `ridge` or `linear`. Reason: without a baseline you cannot tell whether a complex model really helps.
- **Change one thing per round**, and write what changed in `--change`. Reason: when a round changes two things, you cannot tell which one caused the difference.
- **Prevent leakage**: every transform that fits parameters fits only in `src/pipeline.py fit`, and only on the development set. In cross-validation, when a feature fit depends on the target (for example target encoding), fit it inside each fold.
- **Fixed seed**: `--seed` defaults to 0 and goes into the experiment record.
- **Stop conditions**: the success criterion is met, two rounds in a row bring no improvement, or `max_rounds` (default 10) is reached. After each round the training script reports them in `status.json` in the run folder of that run; stop modeling when any one holds.
- **Smoke test first**: when `smoke_test.py` did not pass, or `src/` changed after it, `train.py` refuses the full training. Reason: debugging on the full data wastes a lot of time (DECISIONS 14).
- **Failure handling**: retry the same error at most 3 times. When training fails, give the error message and the run folder of that run to the `debugger` subagent; it returns the cause and a suggested fix. Do not solve it by loosening a check.

## Experiment record

Each round, the training script writes `round.json` in the run folder of that run: round number, model, framework, parameters, change, cross-validation score (mean, standard deviation, each fold), whether it is a baseline, checkpoint path. Only a successful run counts as a round; `run.py --flow <flow> --show` lists all valid rounds (DECISIONS 142). The run folder cannot be edited by hand.

## Overnight and long training

- Run the smoke test first; for a neural network, also use `find_batch_size.py` for a memory trial of one batch.
- Run long training with background Bash (`run_in_background: true`) on `run.py`, so it does not block the conversation. The executor prints the run folder on its first line; during training, use `/loop` to read the `progress.md` there at intervals and decide whether to continue, stop early or handle an error. The notification when the background process ends also wakes you.
- Checkpoints: `train.py` saves one after each fold (`checkpoints/<flow>/round_<N>/fold_<k>.json`); `train_torch.py` and `train_tf.py` save one every epoch. After an interruption, rerun the same round with exactly the same arguments; the finished parts are skipped. An interrupted run has an `exit_code` other than 0 and does not count as a round.
- GPU usage: neural network training writes it to `progress.md` every epoch; `gpu_monitor.py --once` prints only the current sample.
- The conversation must stay open during training: the wake-ups come from the exit notification of background Bash and from `/loop`, and both need the conversation to exist. Do not run overnight training in `claude -p` (DECISIONS 55).
