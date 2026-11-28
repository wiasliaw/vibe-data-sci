# Stage 8: Delivery

**Input**: all earlier outputs. **Output**: a notebook that reruns from the top, a one-page summary. **Review point**: no.

Follow the notebook skill.

1. Write `notebooks/<flow>_delivery.py` (jupytext percent format): load the development set, run the pipeline, reproduce the cross-validation of the best round, and read `reports/<flow>/test_metrics.json` to show the test set results. `holdout` must not appear, and do not evaluate the test set again.
2. Run it from the top: `<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> notebooks/<flow>_delivery.py`. The executor runs it in the sandbox and writes `notebooks/<flow>_delivery.ipynb`. When it fails, fix it until it passes.
3. Write `reports/<flow>/summary.md` (template `templates/summary.md`), one page at most.
4. Register `notebooks/<flow>_delivery.ipynb` and the summary, then `advance`. The flow moves to `done`.

## Check (`delivered`)

For each registered notebook, the latest run through the executor succeeded, the source file did not change after it, and the delivered `.ipynb` is the file that this run wrote; the summary is complete; `src/` and `notebooks/` contain no `holdout`.
