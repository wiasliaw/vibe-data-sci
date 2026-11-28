# Stage 6: Modeling loop

**Input**: features, task brief. **Output**: the experiment record of each round, the checkpoint of the best model. **Review point**: no.

Follow the model-training skill. For the tabular route, read `tabular.md`; for neural networks, read `neural.md`.

## Rules

- Round 1 is a baseline (`dummy`, `logreg`, `ridge`, `linear`); `train.py` blocks other models.
- Change one thing per round, and state what changed in `--change`.
- Stop conditions (any one of the three): cross-validation reaches the success criterion; two rounds in a row show no improvement; `max_rounds` is reached. The training script of each round reports this in the `stop` field of `status.json` in the run folder of that run; `run.py --flow <flow> --show` lists all valid rounds and the latest status. Only a successful run counts as a round (DECISIONS 142).
- You can go back to stage 5 to change features (after the change, rerun the smoke test and the leakage review), but do not touch the test set.
- When the cross-validation score is unreasonably good (for example a single feature that is almost perfect), suspect leakage first, and hand it to `leakage-reviewer` for another review.

## Check (`modeling_stopped`)

At least one round, and round 1 is a baseline; the number of rounds does not exceed the limit; a stop condition holds; the best round has a checkpoint, and a successful run wrote it; `src/predict.py` exists; the smoke test still matches the current `src/`.
