# vibe-data-sci

A data science agent plugin for Claude Code, for personal use. The goal is to automate 80-90% of data analysis and modeling work; a person decides only at a few review points.

A state file and hooks control the flow: a flow cannot advance until its stage check passes, a review point counts as confirmed only when it cites a user message, and the test set is used only through one evaluation script, and is evaluated only once. For what each rule blocks and does not block, see the "Guards" section.

## Install

Requirements:

- Claude Code
- The system `python3` (3.9 or later). The hooks and state scripts use only the standard library
- A Python environment for analysis. Python 3.12 is recommended:

  ```sh
  uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python pandas pyarrow scikit-learn statsmodels openpyxl jupytext nbclient ipykernel
  # Neural networks (one or both)
  uv pip install --python .venv/bin/python torch torchvision transformers
  uv pip install --python .venv/bin/python "tensorflow>=2.18,<2.20" tensorflow-metal keras-hub
  ```

  TensorFlow 2.21 fails to import on Apple Silicon once `tensorflow-metal` is installed, so the version is limited to 2.18 to 2.19.

Load the plugin:

```sh
claude --plugin-dir <path to this repository>
```

## Use

1. Open Claude Code in the analysis folder (with `--plugin-dir`).
2. Run `/vibe-data-sci:init`. It detects the hardware and the backends of the two frameworks, writes `project_profile.md`, and creates the folders and `.claude/settings.json`.
3. Describe your question, or ask to explore the data:
   - Entry A (a clear question): for example, "Use data/customers.csv to predict which customers will churn". The flow goes from stage 0 to stage 8.
   - Entry B (exploration mode): for example, "What is worth noting in this sales data". The flow goes through B1 to B3 and produces candidate findings; each finding you pick enters its own entry A flow and is tested once on the sealed confirmation set. A descriptive finding takes the analysis-only path and recomputes the same estimate on the confirmation set.
4. The agent stops at each review point and gives a one-page summary: what it did, what it found, and what you need to decide. The flow continues only after you reply.
   - Review points of entry A: stage 0 (problem definition), 2 (data profile), 7 (test set evaluation)
   - Entry B adds B1 and B3
   - You can explicitly hand the choice at a review point to the agent (DECISIONS 110, 133)
5. The deliverables are in `reports/` (evaluation report, summary) and `notebooks/` (notebooks that rerun from the start).

Overnight training runs only in an interactive conversation, and the conversation must stay open. When training is interrupted, resume from the checkpoint. Do not run overnight training in `claude -p`, because in an unattended conversation a background Bash is killed after 2 hours at most.

## Plugin contents

| Location | Contents |
|---|---|
| `skills/` | `init`, `data-access`, `data-profiling`, `analysis-workflow`, `model-training`, `notebook`, `data-exploration` |
| `agents/` | `data-profiler`, `leakage-reviewer`, `eval-reviewer`, `debugger`, `finding-reviewer` |
| `hooks/` | `guard_holdout.py`, `guard_sql.py`, `guard_state.py`, `log_prompt.py` |
| `scripts/` | State file (`state.py`), stage check (`check_stage.py`), environment detection, project creation, test set evaluation |
| `templates/` | Templates for the output of each stage |
| `evals/` | Eval tasks, scoring rubric, runner `run_evals.py` |

The spec and the decision log are in `docs/`: `SPEC.md`, `MANIFEST.md`, `MILESTONES.md`, `DECISIONS.md`.

## Guards: what they block and what they do not

The agent only writes code. The executor `scripts/run.py` runs all code in `src/`, the training scripts and the notebooks in macOS `sandbox-exec`, and each run leaves one record in `logs/runs.jsonl`; stage checks accept only runs that succeeded and whose outputs were not changed (DECISIONS 136 to 143).

| Rule | Blocks | Does not block |
|---|---|---|
| The agent's code runs only through the executor | `guard_exec.py` allows only read-only commands or plugin scripts as shell commands; the training scripts, the smoke test and the notebook runner refuse to run outside the executor | Commands that an MCP tool runs |
| Do not read the test set `data/holdout/` before stage 7 | Direct access from tools and shell commands (`guard_holdout.py`); reads inside the executor's sandbox fail and leave a record. The test set can be evaluated only once, only through `evaluate_holdout.py`; the evaluation runs `src/predict.py` in the same kind of sandbox, which cannot write the project and has no network | Code in the sandbox that deliberately starts a program outside the sandbox through other system services (launchd, Apple Events) or a local network service |
| Do not modify `data/raw/` | The files are set read-only; the sandbox cannot write `data/` | A plugin script that writes files with arguments that the agent gives |
| SQL can only be a query | `snapshot.py` connects in read-only mode; `guard_sql.py` blocks non-`SELECT` statements that appear directly in a command, and database command-line tools | When the database account itself is not read-only, writes that run through a plugin script |
| A flow cannot advance until the stage check passes | `state.py` calls `check_stage.py` before it advances; `guard_state.py` blocks direct writes to the state file; the sandbox cannot write `logs/` | The deliberate escapes in the row above |
| The test set is evaluated only once | `evaluate_holdout.py` writes the access record first, and refuses when a record already exists; `guard_state.py` blocks direct writes to `logs/holdout_access.jsonl`; the sandbox cannot write `logs/` | Same as above |
| Results come from recorded runs | Rounds, feature files, checkpoints and notebooks are accepted only when they match a successful record and its sha256 in `logs/runs.jsonl`; `guard_state.py` blocks `Edit` and `Write` writes to the run log, the run folders and `checkpoints/`; before a run, the executor copies the executed file into the run folder; the sandbox cannot read or write `/tmp`; `guard_state.py` blocks writing `.py` files outside the project, and draft code goes in the project's `tmp/` (DECISIONS 149 to 153) | Code written outside the project with an extension other than `.py`, in a place that the sandbox can read (for example `/private/var/folders`), and then read in by `exec`; this code is not in the run log |
| The guard settings must not be changed | `guard_state.py` blocks direct writes by `Edit`, `Write` and shell commands to `.claude/settings*.json` and the plugin directory; the sandbox cannot write the project, the plugin directory, the interpreter folder or `~/.claude` | Same as above |
| The user must confirm each review point | `log_prompt.py` records user messages; `state.py` accepts only confirmations that cite a recorded message; the sandbox cannot write `logs/user_prompts.jsonl` | Same as above |

The Claude Code sandbox is off (DECISIONS 106), because its profile hides the GPU from child processes. The executor's sandbox can use MPS and the network (DECISIONS 137, 140).

## Known limitations

Not verified:

- **CUDA path**: the code supports CUDA, but it was tested only on Apple Silicon (MPS). The CUDA code went through code review only.
- **Cloud data warehouses**: the data access rules for BigQuery, Snowflake and Redshift follow the official documentation, and were not verified with a real connection.
- **API sources**: the data access rules follow the official documentation, and were not verified end to end.
- **Sandbox on Linux**: on Linux, the executor and `evaluate_holdout.py` isolate with `bwrap`; this was not tested.
- **Overnight training longer than 2 hours**: the evals run in `claude -p`, and their training is short. The wake-up for overnight training was tested only once, in an interactive conversation (M0).
- **Model-judged scoring**: the rules of the `judge` check in `evals/rubric.md` are implemented, but no task uses it.

Other limitations:

- **TensorFlow on Apple Silicon uses the CPU**. `tensorflow-metal` 1.2.0 computes wrong results in graph mode. `probe_env.py` lets TensorFlow use the GPU only when the GPU and CPU results agree (DECISIONS 111).
- **Deliberate sandbox escapes are not blocked**. See the "Does not block" column in the section above.
- **The neural network training scripts have no class weight option**. `train_torch.py` and `train_tf.py` do not support it; class weighting works only for the scikit-learn models of `train.py` (pass `class_weight` through `--params`).
- **Stage 7 evaluates only the round with the best cross-validation score**. `evaluate_holdout.py` has no argument to choose a round. When the baseline has the highest score, the test set evaluates the baseline, and the neural network or fine-tuned model has only a cross-validation score.
- **Some thresholds were tuned on the eval data**. Performance on real data is known only after real tasks join the eval set.
- **Out of scope**: audio models (planned for version 1.1), designing image and text architectures from scratch, multi-user collaboration, model deployment.
- **The large-query threshold** is not implemented. `estimate_size.py` only chooses the data path (full load, sample, database-side aggregation), and does not stop to ask you because of query cost.

## Evals

```sh
python evals/build_datasets.py            # build the eval data
python evals/run_evals.py --list          # list the tasks
python evals/run_evals.py --milestone M4  # run the tasks of one milestone
```

`run_evals.py` runs each task with `claude -p --plugin-dir` in a fresh project folder, answers review points with scripted replies, and then decides the pass conditions with code (`evals/rubric.md`). A task that fails runs once more; a task that passes only on the second attempt is recorded as "unstable" and does not count as a pass.

For the latest full eval results and the number of user interventions per task, see the M8 completion record in `docs/MILESTONES.md`.
