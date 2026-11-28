---
name: analysis-workflow
description: Run a data analysis or modeling task end to end in a vibe-data-sci project, from problem definition (stage 0) to a delivered notebook (stage 8), with review points where the user decides. Use when the user asks a question to answer with data, asks to predict or forecast something, or asks to "use the full vibe-data-sci workflow". For open-ended "what patterns are in this data" requests use data-exploration instead.
---

# Analysis flow (entry A)

The state file `logs/workflow_state.json` is the single source of truth. Read it each time you start work, and do not judge progress from the conversation memory:

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py show
```

When the project has no `project_profile.md` yet, run the init skill first. The project interpreter is in the machine-readable block of `project_profile.md` (`"executable"`); the text below writes it as `<py>`.

## Language

Write messages to the user, and the prose you add to reports and notebooks, in the language the
user writes in. Keep fixed strings in English exactly as written in this plugin: report headings,
`Verdict:` lines, `[TO FILL]` markers, and log line formats. `check_stage.py` and the hooks match
them literally, so a translated heading fails the stage check. When you hand work to a subagent,
name the user's language in the brief.

## Stages

| Stage | File to read | Review point |
|---|---|---|
| 0 Problem definition | `stages/0-problem.md` | Yes |
| 1 Data acquisition | `stages/1-acquire.md` | No |
| 2 Data understanding | `stages/2-understand.md` | Yes |
| 3 Routing | `stages/3-route.md` | No |
| 4 Validation design | `stages/4-validation.md` | No |
| 5 Cleaning and features | `stages/5-features.md` | No |
| 6 Modeling loop | `stages/6-modeling.md` | No |
| 7 Evaluation and interpretation | `stages/7-evaluation.md` | Yes |
| 8 Delivery | `stages/8-delivery.md` | No |

Read the file of a stage only when you enter that stage. The pure analysis route skips stages 4 and 6; a pure analysis child flow picked in entry B skips only stage 6, and is confirmed on the confirmation set (DECISIONS 134). `state.py` handles this automatically.

## Advancing

1. Start a new task: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py new-flow --entry A`, and note the flow id it returns (`a1`).
2. Register each output to the current stage with `state.py add-artifact --flow <flow> --path <file>`.
3. When a stage is finished: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py advance --flow <flow>`. It runs `check_stage.py` first; when the check fails, it lists what is missing and the state does not change. Fill in what the list names, and do not bypass it. Reason: the check blocks exactly the gaps that make a conclusion invalid.
4. You cannot edit the state file directly; a hook blocks it. Do not rewrite it with a script either, because that makes the checks meaningless.

## Running code

You only write code; the executor `scripts/run.py` runs it (DECISIONS 136). Bash can run only plugin scripts and read-only commands (`cat`, `ls`, `head`, `grep`, `jq` and similar); the hook `guard_exec.py` blocks other commands, including `python src/x.py`, `python -c`, redirection that writes files, and here-documents (DECISIONS 143). Reason: a hook cannot see the paths that a program reads and writes internally; only the operating system sandbox can block them.

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> <file> [args…]    # a .py in the project (drafts in tmp/ included), a notebook under notebooks/, or a plugin training script
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> -c "<code>"       # a quick look at the data; the code is saved in the record of that run
<py> ${CLAUDE_PLUGIN_ROOT}/scripts/run.py --flow <flow> --show            # valid rounds, latest status, smoke test, recent runs
```

- Write files inside the project, and create them with the `Write` tool: pipeline and prediction code goes in `src/`, notebooks go in `notebooks/`, and one-off check or debugging code goes in `tmp/` (for example `tmp/check_dupes.py`); then run it with `run.py --flow <flow> tmp/<name>.py`. Reason: the executor runs only files inside the project, and copies the file into the record of that run; `tmp/` is not under `src/`, so a change to it does not invalidate the smoke test. Do not write code to `/tmp` or to any other place outside the project, and do not use `-c "exec(open(...).read())"` to load any code file (files in `tmp/` included); to run a file, pass the file to `run.py` directly, because the executor copies only the file that it runs directly: the sandbox cannot read `/tmp`, a hook blocks writing `.py` files outside the project, and code run this way is not in the record, so the result cannot be traced (DECISIONS 149, 151, 153). The sandbox cannot write `tmp/`; write every file that the program produces to `$VDS_RUN_DIR`. The plugin scripts `smoke_test.py`, `train.py`, `train_torch.py`, `train_tf.py`, `finetune_torch.py`, `finetune_tf.py` and `backtest.py` run only this way; a direct call is refused (DECISIONS 141).
- Each run has its own run folder `experiments/<flow>/runs/<run_id>/`; the executor prints the path when it starts. `{run_dir}` in the arguments is replaced with this path; inside the program, use the environment variable `VDS_RUN_DIR`. stdout and stderr are saved there too.
- Inside the sandbox, code cannot read `data/holdout/` or `/tmp`, and can write only the run folder; stages 5 and 6 can also write `checkpoints/<flow>/`. Temporary files go to `$VDS_RUN_DIR/.tmp` (`TMPDIR` already points there) and are deleted when the run ends, so write the files you want to keep to `$VDS_RUN_DIR` (DECISIONS 149, 150). Before the run, the executor copies the file that it runs to `source/` in the run folder; the hash in the record is the hash of this copy (DECISIONS 152). Write the numbers and figures for a report to the run folder first, then write the report with `Write`, and state the `run_id`.
- When a run ends, the executor writes one run record to `logs/runs.jsonl`. The stage checks and `evaluate_holdout.py` use only runs that succeeded (`exit_code` is 0) and whose outputs are unchanged (DECISIONS 142). Run folders, checkpoints and log files cannot be changed with `Write` or `Edit`; a hook blocks it.
- When a run fails (for example with `PermissionError`), read the error message, then fix the code. Do not try to get around the sandbox; the failure means that the code touched a file it must not touch.
- Run the other plugin scripts (`state.py`, `snapshot.py`, `profile.py`, `split.py`, `evaluate_holdout.py` and others) directly, as before.

## Review points

At stages 0, 2 and 7, write a one-page summary with three fixed parts: what was done, what was found, what you need to decide. Then end this turn and wait for the user's reply. Do not decide for the user, and do not confirm by yourself.

After the user replies, vibe-data-sci gives you the `prompt_id` of that message in the context. Record the confirmation with it:

```sh
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py confirm --flow <flow> --prompt-id <prompt_id> --decision "<the user's decision, in one sentence>"
```

Only a user message sent after the flow entered that stage counts; a report from background work does not count. When the user asks for changes, make the changes first and give the summary again; do not record a confirmation.

When the user, after the stage started, explicitly hands the decision to you (for example "on your own judgment" or "go with your recommendation"), and your summary already gave a concrete recommendation: adopt that recommendation, record the confirmation with the message that gave the authorization, and write `--decision` as "User authorized the recommendation: <recommendation>". Reason: the decision still comes from the user, who handed it to you; asking the user again and again to restate the same choice does not make the result more correct. A message from before the stage started is not an authorization.

## Shared rules

- **The test set is sealed in stage 4, and used once, only in stage 7, through `evaluate_holdout.py`**. `data/holdout/` cannot be read, and the word `holdout` must not appear in `src/` or `notebooks/`. Reason: a model choice made after seeing the test set distorts the test score.
- **Fit every transform on the training set only** (imputation, scaling, encoding).
- **When a result is unreasonably good, suspect leakage first, then report**.
- **Build the baseline first**; change one thing per round and record it; fix the random seed.
- **Retry the same error at most 3 times** (DECISIONS 43); after that, stop and write down the situation. When training fails, hand the debugging to the `debugger` subagent.
- **Do not lower the bar to pass a check**: do not delete checks, do not change thresholds, do not rewrite review verdicts. When a check cannot pass, stop and ask the user.
- Do not run overnight training in `claude -p`; run long training as background Bash in an interactive conversation (model-training skill).
