# Version 1 file list

When a file is done, change `[ ]` to `[x]`. The paths and formats were written from memory during planning; for plugin formats, the official Claude Code documentation wins.

Scripts that belong to one skill go under that skill's `scripts/`; scripts shared across skills go in the root `scripts/`.

## Plugin skeleton

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `.claude-plugin/plugin.json` | Plugin definition | Claude Code can load the plugin |
| [x] | `skills/init/SKILL.md` | Project initialization (`/vibe-data-sci:init`; the official documentation says `commands/` is the legacy format) | After it runs, the folder structure, `project_profile.md` and the project settings in `.claude/settings.json` exist (sandbox off, DECISIONS 106) |
| [x] | `hooks/hooks.json` | Hook configuration | The five hook scripts fire; `${CLAUDE_PLUGIN_ROOT}` is in double quotes; `claude plugin validate` gives no hook warning |
| [x] | `hooks/guard_holdout.py` | Before stage 7, blocks direct tool access to `data/holdout/` and the confirmation set | Allows or blocks correctly by the stage of the matching flow in the state file; covers the tools that read files, such as `Read`, `Grep`, `Glob`, `Bash`; standard library only |
| [x] | `hooks/guard_sql.py` | Blocks non-query SQL that appears directly in a command | Write and schema-change statements (including `WITH ... DELETE`, `SELECT ... INTO`) are blocked; `SELECT` is allowed; direct calls to database command-line tools are blocked; standard library only |
| [x] | `hooks/guard_state.py` | Blocks direct writes to the state file and the guard settings | `Edit`, `Write` and `Bash` writes to `logs/workflow_state.json` are blocked; `Edit` and `Write` writes to `.claude/settings*.json`, `logs/user_prompts.jsonl` and the plugin directory are blocked; `state.py` is allowed; standard library only |
| [x] | `hooks/log_prompt.py` | Records user messages on `UserPromptSubmit` | Each message is written to `logs/user_prompts.jsonl`, with `prompt_id` taken from the hook input; standard library only |
| [x] | `hooks/guard_exec.py` | Shell commands allow only plugin scripts and read-only commands (DECISIONS 143) | The agent's code cannot run directly in Bash; plugin scripts that run only through the executor cannot be called directly; command substitution, here-documents, redirects that write files, and environment variable assignments are blocked; standard library only |

## Shared scripts

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `scripts/probe_env.py` | Detects the hardware and environment | Prints the GPU model, GPU memory, CPU, memory, disk, and the GPU backend of each of the two frameworks; supports three cases, CUDA, MPS and CPU only, where MPS and CPU must be tested and CUDA is marked not verified on real hardware; when `import tensorflow` fails, reports the reason and does not abort |
| [x] | `scripts/scaffold.py` | Creates the project folder structure and the project settings | The structure matches SPEC section 9; writes the `.claude/settings.json` of SPEC 7.4; a repeat run does not damage existing files |
| [x] | `scripts/state.py` | Reads and writes the state file | Supports multiple flows; calls `check_stage.py` before an update and refuses when the check fails; refuses a confirmation record that does not cite a recorded `prompt_id`; standard library only |
| [x] | `scripts/check_stage.py` | Verifies the exit conditions of each stage | M1 completes the check framework and the rule registry; the rules of each stage are added in the milestone that builds that stage, and at the end of M7 they cover stages 0 to 8 and B1 to B3; on failure, names what is missing; standard library only |
| [x] | `scripts/evaluate_holdout.py` | The only entry point that reads the test set | Each read writes an access record; a second call for the same flow is always refused; a call before stage 7 is always refused; does not run arbitrary code that the agent passes in |
| [x] | `scripts/run.py` | Executor (DECISIONS 136): runs the notebooks and Python scripts that the agent writes in an operating system sandbox | The sandbox cannot read `data/holdout/` and cannot write `logs/`, the state file or the settings files, and can use the GPU and the network; each run writes one `logs/runs.jsonl` record outside the sandbox; Bash cannot get around it to run the agent's code |

## Subagents

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `agents/data-profiler.md` | Data profile scan | Returns a compact summary, and writes the full report to a file |
| [x] | `agents/leakage-reviewer.md` | Reviews data leakage | Catches the leakage columns injected in the eval set |
| [x] | `agents/eval-reviewer.md` | Reviews whether the evaluation holds | Checks how many times the test set was used, whether the metric matches the task brief, and whether the result is unreasonably good |
| [x] | `agents/finding-reviewer.md` | Reviews exploration findings | Checks whether a finding replicates, whether it has decision value, and whether it is a known fact |
| [x] | `agents/debugger.md` | Troubleshoots training failures | Returns the cause and a suggested fix, and does not loosen checks on its own |

## Templates

| Done | Path | Purpose |
|---|---|---|
| [x] | `templates/project_profile.md` | Hardware, environment, data sources |
| [x] | `templates/task_brief.md` | Stage 0 task brief (with the cap on modeling rounds, default 10) |
| [x] | `templates/scope_brief.md` | B1 scope brief |
| [x] | `templates/workflow_state.json` | State file (structure in SPEC 7.1) |
| [x] | `templates/profile_report.md` | Data profile report and suspicion list |
| [x] | `templates/feature_list.md` | Feature list (source and reason) |
| [x] | `templates/findings.md` | Candidate finding list |
| [x] | `templates/progress.md` | Training progress file |
| [x] | `templates/eval_report.md` | Evaluation report |
| [x] | `templates/summary.md` | One-page summary |
| [x] | `templates/nn_config.yaml` | Neural network hyperparameter settings |
| [x] | `templates/finetune_config.yaml` | Fine-tuning settings |

Done when: the fields of each template are enough for the matching `check_stage.py` check to decide pass or fail.

## Skill: analysis-workflow (main flow)

| Done | Path | Purpose |
|---|---|---|
| [x] | `skills/analysis-workflow/SKILL.md` | Flow overview, review points, shared rules, when to read which supporting file |
| [x] | `skills/analysis-workflow/stages/0-problem.md` | Problem definition |
| [x] | `skills/analysis-workflow/stages/1-acquire.md` | Data acquisition |
| [x] | `skills/analysis-workflow/stages/2-understand.md` | Data understanding |
| [x] | `skills/analysis-workflow/stages/3-route.md` | Routing (five paths) |
| [x] | `skills/analysis-workflow/stages/4-validation.md` | Validation design |
| [x] | `skills/analysis-workflow/stages/5-features.md` | Cleaning and features |
| [x] | `skills/analysis-workflow/stages/6-modeling.md` | Modeling loop |
| [x] | `skills/analysis-workflow/stages/7-evaluation.md` | Evaluation and interpretation |
| [x] | `skills/analysis-workflow/stages/8-delivery.md` | Delivery |

Done when: the main file stays short; each stage file states its inputs, outputs, checks, and whether it needs user confirmation.

## Skill: data-access (data acquisition)

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `skills/data-access/SKILL.md` | Data access rules; the output is always a snapshot plus a source record | The four source types give the same output format |
| [x] | `skills/data-access/sources/csv-excel.md` | File sources | |
| [x] | `skills/data-access/sources/rdbms.md` | Relational databases | |
| [x] | `skills/data-access/sources/warehouse.md` | Cloud data warehouses | Covers BigQuery, Snowflake, Redshift; the file states that it was not verified with a real connection |
| [x] | `skills/data-access/sources/api.md` | API | |
| [x] | `skills/data-access/scripts/estimate_size.py` | Estimates the row count and size, and suggests a path | Returns one of three: full load, sample, database-side aggregation |
| [x] | `skills/data-access/scripts/snapshot.py` | Exports a Parquet snapshot and a source record; the only entry point that runs SQL | Connections open in read-only mode; non-query statements are refused; the snapshot is set read-only; the record holds the query text, the time and the row count |

## Skill: data-profiling (data understanding)

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `skills/data-profiling/SKILL.md` | Data profile flow; can be used on its own | Can be called without the full flow |
| [x] | `skills/data-profiling/scripts/profile.py` | Tabular data profile | Column types, missing values, distributions, anomalies, duplicates, relation to the target |
| [x] | `skills/data-profiling/scripts/profile_media.py` | Image and text profile | Image sizes, text lengths, class distribution, duplicate samples |

## Skill: data-exploration (exploration mode)

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `skills/data-exploration/SKILL.md` | The flow of B1 to B3 | The output is hypotheses, which feed into stage 0 |
| [x] | `skills/data-exploration/scripts/scan.py` | Systematic scan | Correlations, group differences, trend breaks, anomalies; before it starts, splits off the scan set, the replication set and the confirmation set; reads only the scan set; seals the confirmation set the same way as `data/holdout/` |
| [x] | `skills/data-exploration/scripts/replicate.py` | Replicates findings on the replication set | A finding that does not replicate stays off the list; does not read the confirmation set |
| [x] | `skills/data-exploration/reference/known_facts.md` | The user's known facts | Has a format for adding pick and drop reasons |

## Skill: notebook

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `skills/notebook/SKILL.md` | Structure rules, editing as `.py`, how to run | |
| [x] | `skills/notebook/scripts/run_notebook.py` | Runs a notebook in full from the start | When any cell fails, reports its position and the error |

## Skill: model-training (model training)

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `skills/model-training/SKILL.md` | Shared rules: baseline first, leakage prevention, experiment log, stop conditions, overnight mechanism | |
| [x] | `skills/model-training/tabular.md` | Tree models | |
| [x] | `skills/model-training/neural.md` | Neural networks (both frameworks) | Includes early stopping, mixed precision, and the requirement to compare with tree models |
| [x] | `skills/model-training/timeseries.md` | Time series | Includes the time-based split, backtesting, simple baselines |
| [x] | `skills/model-training/vision.md` | Image fine-tuning | Includes the choice of pretrained model, data augmentation, split by source |
| [x] | `skills/model-training/text.md` | Text fine-tuning | Includes the length distribution and the truncation strategy |
| [x] | `skills/model-training/scripts/split.py` | Splits and seals the test set | Supports random, stratified and group splits; a flow from entry B uses the confirmation set as its test set instead, and does not re-split |
| [x] | `skills/model-training/scripts/split_time.py` | Time-based split | The test set is later in time than the training set |
| [x] | `skills/model-training/scripts/smoke_test.py` | Runs the whole pipeline end to end on a small sample | On failure, full training must not start |
| [x] | `skills/model-training/scripts/train.py` | Tree model training | Background run, checkpoints, resume, progress file |
| [x] | `skills/model-training/scripts/train_torch.py` | PyTorch training | Same as above; the config file sets the backend |
| [x] | `skills/model-training/scripts/train_tf.py` | TensorFlow training | Same as above; same interface as the PyTorch version |
| [x] | `skills/model-training/scripts/find_batch_size.py` | Finds a batch size from the available memory | Returns the largest value that does not run out of memory |
| [x] | `skills/model-training/scripts/gpu_monitor.py` | Writes GPU usage to the progress file | Passes on real MPS hardware; CUDA is implemented but marked not verified on real hardware; no error when there is no GPU |
| [x] | `skills/model-training/scripts/lag_features.py` | Lag features | Uses no future information |
| [x] | `skills/model-training/scripts/backtest.py` | Backtest | Rolling or expanding window |
| [x] | `skills/model-training/scripts/finetune_torch.py` | PyTorch fine-tuning | Background run, checkpoints, resume |
| [x] | `skills/model-training/scripts/finetune_tf.py` | TensorFlow fine-tuning | Same as above; pretrained models come from KerasHub (Transformers v5 removed TensorFlow) |
| [x] | `skills/model-training/scripts/dataloaders/image.py` | Image data loading | |
| [x] | `skills/model-training/scripts/dataloaders/text.py` | Text data loading | |

## Eval set

| Done | Path | Purpose | Done when |
|---|---|---|---|
| [x] | `evals/build_datasets.py` | Loads public datasets, injects problems, generates synthetic data, loads data into SQLite | Reproducible (fixed seed) |
| [x] | `evals/tasks.yaml` | For each task: the question, the data, the scripted reply for each review point, the pass conditions, the milestone it belongs to | About 20 tasks, covering every item of "How the data is altered" in SPEC section 12 |
| [x] | `evals/run_evals.py` | Runs the evals and collects the results | Starts the agent as "How evals run" in SPEC section 12 describes; can run only the tasks of chosen milestones; reruns a failed task once and marks the "unstable" ones |
| [x] | `evals/rubric.md` | Scoring rubric | |

## Total

81 files in total: 7 skill main files (including `init`), 19 skill supporting files, 34 Python scripts (including hooks, data loading modules and eval scripts), 5 subagents, 12 templates, 2 eval config files, and 1 each of the plugin definition and the hook configuration.
