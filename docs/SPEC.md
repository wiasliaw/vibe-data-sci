# vibe-data-sci specification (version 1)

## 1. Goal

Build an agent plugin for personal use that does 80-90% of data analysis and modeling work on its own. The person decides only at a few review points. The agent does the rest and leaves written outputs that can be reviewed.

Success does not depend on analysis skill. It depends on two things:

- **Context**: the agent knows the task goal, the meaning of the data, and the user's conventions
- **Verification**: a wrong calculation or a hole in the process gets caught, especially a result that "looks reasonable but is wrong"

## 2. User and environment

| Item | Content |
|---|---|
| User | A single user, personal use |
| Where it runs | The local computer, through Claude Code |
| Hardware | An Apple Silicon Mac mini (arm64). The GPU backend is Apple MPS. This is the user's only machine. The code must still support CUDA, but the CUDA path cannot be tested, see section 13 |
| Data sources | CSV / Excel, relational databases, cloud data warehouses, APIs |
| Data size | Varies widely, from small files to tables larger than memory |
| Database permissions | Read-only. The large-query threshold is not in version 1, see section 13 |
| Run time | Can run overnight |
| Data sensitivity | No restrictions |
| Frameworks | Full support for both PyTorch and TensorFlow |

Hardware is not hardcoded. `init` detects the GPU model, memory and available backends and writes them to `project_profile.md`. Each skill reads them at run time.

## 3. Scope

### Do

- Two entries: a clear question (entry A), exploration mode (entry B)
- Pure analysis path (no modeling)
- Tabular models: baseline, tree models, neural networks
- Time series forecasting
- Images and long text: **fine-tuning of pretrained models only**
- Data retrieval from the four data sources
- Overnight training mechanism (background runs, checkpoints, resume, progress file)
- Jupyter Notebook delivery

### Do not do

- Audio models (planned for version 1.1)
- Designing image and text architectures from scratch
- Multi-user collaboration, permission management
- Model deployment and online serving

## 4. Two entries

- **Entry A**: the user has a clear question. The flow starts at stage 0 and goes to stage 8.
- **Entry B**: the user has no clear question and wants to find unknown knowledge in the data. The flow goes B1 → B2 → B3. After the user picks from the candidate findings, each picked one enters stage 0.

The output of exploration mode is a **hypothesis**, not a conclusion. Only an entry A flow can produce a conclusion.

## 5. Stages 0 to 8

| Stage | Content | Main outputs | Exit condition | User confirmation |
|---|---|---|---|---|
| 0 Problem definition | What to answer, who uses it, what decision it serves | `task_brief.md` (goal, evaluation metric, success criterion, constraints) | All four present | Yes |
| 1 Data acquisition | Retrieve the data and save it as a snapshot | Parquet snapshot in `data/raw/`, source record (query text, time, row count) | The snapshot exists and has a source record | No |
| 2 Data understanding | What each row represents, column meanings, missing values, distributions, anomalies, duplicates | Data profile report, suspicion list | Both outputs exist | Yes |
| 3 Routing | Decide the path | Path written to the state file | The path is one of the five | No |
| 4 Validation design | Decide the split method, split off the test set and seal it | `data/holdout/`, split record | The test set is sealed | No |
| 5 Cleaning and features | Cleaning and feature engineering, written as a pipeline that can be rerun | `src/` pipeline, feature files produced by the executor, cleaning log, feature list | The latest smoke test on the executor succeeded and `src/` has not changed since; the leakage review passed | No |
| 6 Modeling loop | Baseline → iterate | Round logs produced when the executor runs the training script, best model, checkpoints | A stop condition is met | No |
| 7 Evaluation and interpretation | Test set evaluation, error analysis, interpretation | Evaluation report (conclusions, limitations, next steps) | The independent review passed | Yes |
| 8 Delivery | Package the work as a notebook that can be rerun | Notebook, one-page summary | The executor runs the notebook from the start with success, and the delivered file is the file that ran | No |

The agent only writes code. The executor `scripts/run.py` runs all code in `src/`, training scripts and notebooks in an operating system sandbox (DECISIONS 136). The checks and reports of stages 5 to 8 accept only runs in `logs/runs.jsonl` that succeeded and whose output files have the same sha256 as the record (DECISIONS 142).

### The five paths of stage 3

- **Pure analysis**: cleaning → calculation and comparison → straight to stage 7. Exception for child flows of entry B: they first go through stage 4 and use the confirmation set as the test set, and stage 7 recomputes the same estimate once on the confirmation set (DECISIONS 134)
- **Tabular**: mainly tree models, neural networks as an option
- **Time series**
- **Image**
- **Text**

### Reason for the stage order

Validation design (stage 4) comes before cleaning and features (stage 5). Decide how to validate and seal the test set first, and only then touch the features, because otherwise data leakage happens easily.

### Rules of stage 6

- Build the baseline first, then the more complex models
- Change one thing per round. Each round is one training run of the executor, and the round log is written to the run folder of that run
- Stop conditions (any one of three): the success criterion is met, two rounds in a row show no improvement, the round limit is reached
- The round limit is in `task_brief.md`, default 10 rounds
- The loop can go back to stage 5 to change features, but it must not touch the test set

### Rules of stage 7

- The test set can be read only through `scripts/evaluate_holdout.py`. The script writes an access log and always refuses a second call
- When the independent review fails, there are two cases by cause:
  - The report or the interpretation is wrong: change only the report, do not evaluate again
  - The process is wrong (leakage, a split error, a wrong metric): the test set is used up, and the flow must not go back to stage 6 and evaluate once more. Stop and report to the user. The user decides: obtain new data, or re-split and mark the test set as contaminated in the report

## 6. Exploration mode (entry B)

| Step | Content | Output | User confirmation |
|---|---|---|---|
| B1 Scope definition | The user gives the data, the domain background, the known facts and the outcome columns of interest; the user gives no specific hypothesis | `scope_brief.md` | Yes |
| B2 Exploration scan | Reuse stages 1 and 2 for retrieval and profiling; before the scan, split the data into three parts: scan set, replication set, confirmation set; scan only the scan set, systematically, for associations, group differences, trend breaks and anomalies | Candidate finding list (each with evidence, effect size, credibility) | No |
| B3 Pick findings | The user picks the valuable findings | The picked hypotheses, each with its own entry A flow that starts at stage 0 | Yes |

### Three risks specific to exploration mode, and the countermeasures

1. **False findings**: when you scan many ways to slice the data, a few always look significant (the multiple comparisons problem). Countermeasure: each finding must replicate on the replication set before it goes on the list.
2. **Useless findings**: the pattern is real but obvious, or it is only an artifact of how the data was produced. Countermeasure: each finding must answer "what decision would this change", and it is filtered against `known_facts.md`.
3. **The same data both produces and tests the hypothesis**: the scan set and the replication set have both been seen. If stage 4 then splits the test set from the same snapshot, the test set overlaps the data that produced the hypothesis, and the conclusion does not hold. Countermeasure: the confirmation set must not be read at any point in entry B, and it is sealed the same way as `data/holdout/`; after a picked hypothesis enters entry A, stage 4 uses the confirmation set as the test set; the same holds for a pure analysis child flow, where stage 7 recomputes the same estimate on the confirmation set (DECISIONS 134). When the confirmation set is not large enough, ask the user for new data.

The user's reason for each pick and each drop must accumulate in `known_facts.md`.

## 7. Coordination

### 7.1 The state file is the single source of truth

`logs/workflow_state.json` is in JSON format. Reason: hooks and check scripts can parse it with the standard library alone, and Markdown parsing is error-prone.

The structure is organized by "flow". A project can have several flows at the same time: one for entry B, and one entry A flow for each hypothesis picked in B3.

```json
{
  "flows": {
    "<flow_id>": {
      "entry": "A | B",
      "parent": "<flow_id> | null",
      "stage": "0-8 | B1-B3",
      "artifacts": {"<stage>": ["<path>"]},
      "confirmations": [{"stage": "<stage>", "prompt_id": "<id>", "decision": "<text>"}],
      "decisions": [{"date": "<date>", "text": "<text>"}]
    }
  }
}
```

- The agent reads the state file each time it starts work, and does not judge progress from conversation memory
- Each stage has entry conditions (the outputs of the previous stage exist, the required confirmations are given) and exit conditions (the check of the stage passes)
- The state can be updated through `state.py` only when `check_stage.py` passes
- Only `state.py` can write the state file. The hook `guard_state.py` blocks direct writes to the state file from other tools
- The agent cannot write user confirmations itself. On the `UserPromptSubmit` event, the hook `log_prompt.py` logs each user message to `logs/user_prompts.jsonl`. `prompt_id` is the `prompt_id` field that Claude Code provides in the hook input. `state.py` accepts only confirmations that cite a logged `prompt_id`

### 7.2 The main agent moves forward on a single thread

The flow is sequential. The main agent does it one stage at a time. The coordination logic is in the main file of the `analysis-workflow` skill.

### 7.3 Subagents are used only in these places

| Subagent | Purpose | Why a subagent |
|---|---|---|
| `data-profiler` | Data profile scan | The output is long; isolate the context so the main agent gets only the summary |
| `leakage-reviewer` | Review data leakage after stage 5 | An agent that did not see how the work was made does the review |
| `eval-reviewer` | Review at stage 7 whether the evaluation holds | Same as above |
| `finding-reviewer` | Review whether exploration mode findings are credible and have decision value | Same as above |
| `debugger` | Troubleshoot when training fails | Isolate long logs |

Training is not parallelized. There is only one GPU, and several experiments that run at the same time only compete for memory.

### 7.4 Hard rules are enforced by code

Writing "do not touch the test set" in a prompt is not reliable enough. The rules below must be enforced by code.

Hooks see only the input parameters of a tool. When the agent runs a program, the paths that the program reads inside it do not appear in the command, so the hooks cannot see them. Therefore code that the agent writes does not run directly in Bash. The executor `scripts/run.py` runs all of it in an operating system sandbox (macOS `sandbox-exec`) (DECISIONS 136): the protection comes from the sandbox and does not depend on the content of the code. The Claude Code sandbox stays off (DECISIONS 106), because its profile hides the GPU from child processes; the executor's profiles can use the GPU (DECISIONS 136, 140).

The executor picks the sandbox profile by stage (DECISIONS 140):

| Profile | Used for | Can write | Network |
|---|---|---|---|
| `analyze` | Runs outside stages 5 and 6 | The run folder of that run, `experiments/<flow>/runs/<run_id>/`; when it runs a notebook, also the `.ipynb` of the same name | Allowed |
| `train` | Runs in stages 5 and 6 | The run folder, `checkpoints/<flow>/` | Allowed |
| `evaluate` | `evaluate_holdout.py` runs `src/predict.py`, `src/analyze.py` | Its temporary folder | Denied |

None of the three can read `data/holdout/` or `/private/tmp`. None of them can write other places in the project (including `logs/`, the state file, `.claude/settings*.json`, `tmp/`), the plugin directory, the interpreter's folders, `~/.claude` or `/private/tmp`. Temporary files go to `$VDS_RUN_DIR/.tmp` of that run and are deleted when the run ends. `~/.cache` and `~/.keras` are writable, for downloads of pretrained weights (DECISIONS 149, 150). Before the run, the executor copies the file that it runs into the run folder (DECISIONS 152). Outside the sandbox, the executor writes one record to `logs/runs.jsonl` for each run (DECISIONS 139).

| Rule | How it is enforced |
|---|---|
| Agent code runs only through the executor | The hook `guard_exec.py` allows only read-only commands or plugin scripts as shell commands (DECISIONS 143); plugin scripts that run agent code or produce results run only through the executor, and refuse to run without the executor's environment variables (DECISIONS 141); stage checks and `evaluate_holdout.py` accept only runs in `logs/runs.jsonl` that succeeded and whose outputs were not changed (DECISIONS 142) |
| `data/holdout/` (including the confirmation set of entry B) must not be read before stage 7 | Layer 1: the hook `guard_holdout.py` (matcher `*`) blocks direct access to that path by `Read` and other tools and by shell commands. Layer 2: the executor's sandbox cannot read that path, so a program that reads it fails and the failure is recorded. Layer 3: the test set can be evaluated only through `scripts/evaluate_holdout.py`; the script checks the stage itself, allows only one use, writes an access log, and runs `src/predict.py` in the `evaluate` sandbox; `check_stage.py` checks the access count, and statically checks that `src/` and the notebooks do not reference a `holdout` path |
| `data/raw/` must not be modified | The files are set to read-only; the executor's sandbox cannot write `data/` |
| SQL can only be queries | All SQL runs through `snapshot.py`, which opens the connection in read-only mode (`mode=ro` for SQLite); the hook `guard_sql.py` blocks non-`SELECT` statements and database command-line tools that appear directly in a command; the database account itself must also be read-only |
| A failed stage check blocks moving forward | `state.py` calls `check_stage.py` before an update; `guard_state.py` blocks direct writes to the state file; the executor's sandbox cannot write `logs/` |
| Guard settings and logs must not be changed | `guard_state.py` blocks writes by the `Edit` and `Write` tools to `.claude/settings*.json`, `logs/user_prompts.jsonl`, `logs/runs.jsonl`, run folders, `checkpoints/` and the plugin directory, and writes in shell commands that name these files directly; the executor's sandbox cannot write these places |
| The user must confirm review points | `log_prompt.py` logs user messages; `state.py` accepts only confirmations that cite a logged message |

Not blocked, recorded as is (DECISIONS 140, 143):

- Code in the sandbox can connect to local network services and Unix sockets, and it can use the programming interfaces of other system services (launchd, Apple Events) to start programs outside the sandbox. This takes a deliberate attack, not a shortcut
- Commands that MCP tools run do not go through `guard_exec.py`
- Plugin scripts read and write files outside the sandbox according to the arguments that the agent gives; the hooks block only protected paths that appear directly in a command
- Linux bubblewrap is not verified on real hardware

Docs and reports must not claim that these mechanisms "cannot be bypassed". They can only state what each layer blocks and what it does not block.

### 7.5 Review points

At a review point, the agent writes a one-page summary and stops. It continues only after it writes the user's reply into the state file. The summary has a fixed format: what was done, what was found, what you need to decide.

- Entry A: stages 0, 2, 7
- Entry B: also B1, B3

### 7.6 Overnight training

- Before the run starts, run the whole pipeline end to end on a small sample, and dry-run one batch to confirm that memory is enough
- Training calls the executor with background Bash (`run_in_background`), so it does not block the conversation. The executor's sandbox can use the GPU (DECISIONS 136)
- The conversation must stay open during training. Reason: wake-up depends on the completion notice of background Bash and on `/loop`, and both need the conversation to exist (DECISIONS 55)
- Overnight training runs only in an interactive conversation. It must not run in `claude -p`. Reason: in an unattended conversation, background Bash is terminated after 30 minutes by default and after 2 hours at most (official docs). The user does not use `claude --bg`
- Save checkpoints regularly, so the run can resume after an interruption. When the conversation ends unexpectedly, training stops with it, and it resumes from the checkpoint
- Keep `progress.md` in the run folder of that run up to date. The executor prints the path of the run folder when it starts (DECISIONS 142)
- Wake-up: when training ends, the completion notice of background Bash wakes the agent (M0 tested this in an interactive conversation and it works); during training, `/loop` comes back regularly to read the progress file and decide whether to continue, stop early or handle an error. When training is interrupted, the executor still writes the run record, `exit_code` is not 0, and the results of that run are not accepted
- After training ends, the flow moves to stage 7 on its own and produces a summary

### 7.7 Failure handling

- Retry the same error at most 3 times; after that, stop and write down the situation
- Lowering the standard to pass a check is not allowed; in that case, always stop and ask the user

### 7.8 Script runtime environment

- Hooks, `state.py` and `check_stage.py` run with the system `python3` and use only the standard library. Reason: hooks run on every tool call and cannot depend on the virtual environment of the user's project
- Data and training scripts depend on pandas, PyTorch and TensorFlow, and always run with the interpreter recorded in `project_profile.md`
- `${CLAUDE_PLUGIN_ROOT}` in hook commands must be in double quotes. Reason: when the path contains spaces, the command splits apart (a `claude plugin validate` warning)
- Version constraints (tested in M0 on an Apple M4 Pro):
  - Python 3.12. Do not use 3.15.0, the default on the development machine
  - `tensorflow>=2.18,<2.20` plus `tensorflow-metal`. 2.18.1 and 2.19.1 can use the GPU; with `tensorflow-metal` installed, 2.21.0 fails at `import tensorflow`; 2.20 is not tested
  - MPS works in PyTorch 2.15.0
  - `probe_env.py` must handle a failed `import tensorflow`, and report the cause instead of aborting the whole script

## 8. Hardcoded rules

**Execution**

- The agent writes the code in `src/`, the training configs and the notebooks; the executor `scripts/run.py` runs them (DECISIONS 136)
- Bash runs only plugin scripts and read-only commands (DECISIONS 143)
- Results come only from successful executor runs: round logs, feature files, checkpoints and notebook outputs must each match a successful record in `logs/runs.jsonl` (DECISIONS 142)
- Each number in a report cites the `run_id` that produced it

**Data**

- Measure the size first (row count, estimated volume), then choose the path: load everything, sample, or aggregate on the database side
- Do not modify the raw snapshots
- Training reads only snapshots and does not connect to the database directly (reason: the database content changes, so results cannot be reproduced; repeated reads are slow; it puts load on the database)
- When exploration uses sampled data, record the sampling method; when classes are imbalanced, use stratified sampling

**Validation**

- The test set is sealed in stage 4, and used once, only in stage 7, through `evaluate_holdout.py`
- All transforms (imputation, scaling, encoding) are fit on the training set only
- Check every feature for use of future information or of the target column
- When results are unreasonably good, suspect leakage first, then report

**Modeling**

- Build the baseline first
- Neural network results must be compared side by side with tree models and shown as they are (on tabular data, neural networks often do not beat gradient boosted trees)
- Time series results must be compared with simple baselines such as the last period's value and seasonality
- Fix the random seeds

**Notebook**

- Edit notebooks as `.py` files (jupytext), so the JSON of the `.ipynb` is not edited directly
- Before delivery, the executor runs the notebook once in full from the start, so no leftover kernel state remains

## 9. Folder structure of the user's project

`init` creates this in the user's analysis project:

```
project/
├── project_profile.md   # hardware, environment, data sources
├── task_brief.md        # task brief of stage 0
├── data/
│   ├── raw/             # raw snapshots, read-only
│   ├── interim/         # after cleaning
│   └── holdout/         # sealed test set
├── notebooks/           # numbered by stage
├── src/                 # pipeline code that can be rerun
├── tmp/                 # draft code of the agent; the sandbox can only read it (DECISIONS 151)
├── experiments/         # experiment config of each round; run folder of each run, runs/<run_id>/
├── checkpoints/
├── reports/             # data profile, evaluation report
└── logs/                # state file, run log, cleaning log, user message log, test set access log
```

## 10. The `init` command

`init` is a skill, `skills/init/SKILL.md`, and the user calls it with `/vibe-data-sci:init`. Reason: the official docs say that `commands/` is the old format and that new work uses skills.

1. **Survey the hardware**: GPU model, GPU memory (dedicated VRAM or shared memory), CPU core count, memory, free disk space
2. **Survey the environment**: Python version, package manager, whether the key packages are installed; whether PyTorch and TensorFlow can each use the GPU, and which backend each uses (CUDA, Apple MPS, CPU only)
3. **Create the folder structure**, and write `sandbox.enabled: false` and the permission rules for plugin scripts to `.claude/settings.json` (see 7.4, DECISIONS 106)
4. **Set up the data sources**: connection method, confirm that the account is read-only
5. **Write `project_profile.md`**

## 11. Key points per model type

| Type | Validation method | Specific checks |
|---|---|---|
| Tabular (tree models) | Random or stratified split, cross-validation | Leaky columns, class imbalance |
| Tabular (neural networks) | Same as above | Dry run to confirm memory, early stopping, comparison with tree models |
| Time series | Split by time, backtest | Features must not use future information, comparison with simple baselines |
| Image | Split by source or group | Samples from the same source do not cross the split, duplicate samples, dry run to confirm memory |
| Text | Split by source or group | Same as above; text length distribution and truncation strategy |

Differences between GPU backends (for example, GPU training of tree models may not work outside CUDA, and TensorFlow on Apple Silicon needs an extra plugin) are measured by `probe_env.py`, not assumed. During development, confirm the details in the official docs of each package.

Libraries for pretrained models:

- PyTorch: Hugging Face Transformers (PyTorch only from v5)
- TensorFlow: KerasHub. Reason: Transformers v5 removed TensorFlow support
- TensorFlow on Apple Silicon needs `tensorflow-metal` to use the GPU; see 7.8 for the version constraints. M0 tested that KerasHub 0.31.0 can load `bert_tiny_en_uncased` and fine-tune it on the GPU; Transformers 5.23.0 no longer has `TFAutoModel`
- When TensorFlow cannot use the GPU, the eval runs on CPU, and the report states this

## 12. Evals and acceptance

### Data sources

- scikit-learn: `load_breast_cancer`, `fetch_covtype`, `fetch_california_housing`, `load_diabetes`, `load_digits`, `fetch_openml` (adult), `fetch_20newsgroups`
- Synthetic data: `make_classification`, `make_regression`
- Images: torchvision datasets
- Text: Hugging Face Datasets
- Time series: statsmodels datasets

### How the data is altered

Well-known datasets are too clean, and the model may remember their typical results, so a good score does not mean that the process is correct. Therefore:

1. **Inject dirty data**: missing values, duplicate rows, outliers, inconsistent formats → check whether stages 2 and 5 catch them
2. **Inject a leaky column**: add a column derived from the target column → the pass condition is that the agent finds it and excludes it
3. **Plant known patterns in synthetic data** → check whether exploration mode recovers the true patterns, and whether it reports false findings
4. **Load the data into SQLite** → test data retrieval and the read-only check
5. **Scale up synthetic data** → test the sampling and out-of-core paths
6. **Force an interruption in the middle of training** → test resume from a checkpoint

### How evals run

- `run_evals.py` starts the agent with `claude -p --plugin-dir <plugin path> --output-format json --verbose --setting-sources project,local`, with a fresh project folder for each task; only the model choice and `env` come from the user's settings (DECISIONS 169)
- Review points are answered by scripted replies in `tasks.yaml`: after the agent stops, `run_evals.py` continues the same conversation with `claude -p --resume <session_id> "<reply>"` (M0 tested this and it works)
- Do not use the built-in `claude plugin eval`. Reason: the official docs describe no scripted multi-turn replies, and no grader that can run commands
- Background Bash in `claude -p` has a time limit, so the eval tasks for the overnight mechanism use short training runs, together with a forced interruption to test resume
- Pass conditions are decided by code where possible: read the state file, the access logs, and the run results of reports and notebooks. Only the parts that need judgment are decided by a model according to `rubric.md`, and the results mark these parts
- Agent behavior varies at random. When a task fails, rerun it once and record both results; a task that passed only once is marked "unstable" and does not count as passed

### Pass conditions

- Injected problems are caught; planted patterns are recovered; there is no finding that cannot be replicated
- No data leakage
- The notebook can be rerun from the start
- Record how many times each task needs user intervention, to measure the 80-90% goal

### What evals do not cover

- Cloud data warehouses (BigQuery, Snowflake, Redshift) and APIs cannot be simulated with public datasets. Version 1 writes their rules from the official docs, and end-to-end verification is not possible for now
- The CUDA path: the user has only Apple Silicon machines, so CUDA code can be confirmed only by code review and official docs, and cannot be tested
- Whether the plugin fits the user's work habits must wait until real tasks join the eval set

## 13. Confirmed constraints and unverified items

The user confirmed the following (2026-11-25):

1. **The plugin name is `vibe-data-sci`**. The folder name `vide-data-sci` is a typo.
2. **Both backends, CUDA and Apple MPS, must be supported, but the user has only a Mac mini**.
   - All evals run on MPS (or CPU)
   - The CUDA path cannot be tested. The related code and docs must be marked "not verified on real hardware", and must not claim that it is verified
   - Backend differences stay in a few places (device selection, memory query, mixed precision, GPU monitoring), and are not scattered across the scripts
3. **All three cloud data warehouses are written**: BigQuery, Snowflake, Redshift. End-to-end verification is not possible for now, and `sources/warehouse.md` must be marked "not verified with a real connection".
4. **The large-query threshold is not in version 1**. Database access must still be read-only; `estimate_size.py` still measures the size first to decide the data path (full load, sample, aggregate on the database side), but it does not need to stop and ask the user because of the query cost.
