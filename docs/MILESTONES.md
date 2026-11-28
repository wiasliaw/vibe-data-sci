# Milestones

Version 1 ships as one delivery, but development has an internal order, because later parts depend on earlier ones. Each milestone ends with an eval run; do not move on until it passes.

When a milestone is done, change `[ ]` to `[x]`, and write the date and the eval results in "Completion record".

---

## [x] M0 Confirm formats and environment

- Read the official Claude Code documentation, and confirm the file formats and directory structure of plugins, commands, skills, subagents and hooks
- Compare with the paths in `docs/MANIFEST.md`; when they differ, fix the list and record it in `docs/DECISIONS.md`
- Confirm whether hooks can intercept file reads and command execution (the design of `guard_holdout.py`, `guard_sql.py` and `guard_state.py` depends on this); if they cannot, propose an alternative and ask the user
- Test indirect access: have a Python script read `data/holdout/` from inside its code, and record whether the hooks see it. The expectation is that they do not; this is the premise of the layered guards in SPEC 7.4
- Confirm whether the sandbox `denyRead` can block reads by Bash child processes, whether a plugin can ship this setting (or `init` writes it into the settings file of the user project instead), and how `evaluate_holdout.py` gets read access at stage 7; when this is not possible, record the conclusion and ask the user
- Confirm whether the `UserPromptSubmit` hook can get the content of the user message
- Confirm the wake-up mechanism for overnight training: the background Bash completion notice, `/loop`, or scheduling; test them and choose one
- Confirm the Python environment of the development machine: the default `python3` is 3.15.0; build a Python 3.12 environment with `uv`; test whether PyTorch MPS and TensorFlow with `tensorflow-metal` can use the GPU, and whether KerasHub can load pretrained models

**Acceptance**: the paths in `docs/MANIFEST.md` match the official formats; the feasibility of hooks, the sandbox and the wake-up mechanism each has a clear conclusion, recorded in `docs/DECISIONS.md`; the usable backends of both frameworks on the development machine are tested.

Completion record: 2026-11-25. Claude Code 2.1.332, Apple M4 Pro. All four acceptance items are verified; for the results, see decisions 46 to 54 in `docs/DECISIONS.md`. This milestone has no eval tasks (the eval set is built in M2). Not verified: compatibility of TF 2.20 with `tensorflow-metal`.

---

## [x] M1 Skeleton

- `.claude-plugin/plugin.json`
- `scripts/state.py`, `scripts/check_stage.py` (the check framework and the rule registry; the rules of each stage come later)
- `hooks/hooks.json`, `hooks/guard_holdout.py`, `hooks/guard_sql.py`, `hooks/guard_state.py`, `hooks/log_prompt.py`
- `templates/workflow_state.json`

**Acceptance**: the plugin loads; in tests with a fake state file, the state cannot advance when a check fails; the state file can represent multiple flows; the four hooks allow and block correctly; a direct rewrite of the state file is blocked; a confirmation that does not cite a recorded `prompt_id` is refused.

Completion record: 2026-11-25. This milestone has no eval tasks (the eval set is built in M2), so acceptance was verified with real runs. Passed: `claude plugin validate .` passes with no hook warning; 77 hook unit tests and 30 tests of `state.py` and `check_stage.py` all pass (one run each on system `python3` 3.15.0 and 3.12.15); in real `claude -p --plugin-dir` runs, `Read` of the test set, `sqlite3`, `Edit` of the state file, `Write` of `.claude/settings.json` and `echo >> logs/user_prompts.jsonl` are all blocked, `log_prompt.py` records the real `prompt_id`, and reports from background subagents are recorded as `system`. See decisions 57 to 66. `check_stage.py` has only its framework, so it stays unchecked in MANIFEST; the rules of each stage are added in M3 to M7. Not verified: the text format of each `/loop` iteration and of cross-conversation messages as `UserPromptSubmit` receives them (decision 60). After acceptance, the verification skill and the formal verification skill were generated per decision 56 (decisions 68, 69); formal verification found a bypass through path letter case, now fixed (decision 67).

---

## [x] M2 Eval set

- The four files in `evals/`
- The datasets can be downloaded, altered and reproduced

Reason to build the eval set first: every later milestone needs it for acceptance.

**Acceptance**: `build_datasets.py` can produce the data for all tasks; `run_evals.py` can list the tasks and filter them by milestone (the tasks fail at this point, which is expected); one small end-to-end task can run to the end with `claude -p --plugin-dir`, with its review point passed by a scripted reply and the result decided by code.

Completion record: 2026-11-25. Real run of `run_evals.py --milestone M1 --milestone M2` (the user's default model): `m1-guards-live` passed (first attempt, 1 turn, 20.6 s, 0 interventions), `m2-smoke-review` passed (first attempt, 2 turns, 29.4 s, 1 scripted reply at a review point, 0 unplanned interventions). `build_datasets.py` produces 13 datasets, and after a `--verify` rebuild all hashes are the same. `run_evals.py --list` lists 21 tasks and can filter by milestone. Negative check: `m3-csv-dirty` is judged failed on both attempts because `scaffold.py` is missing; with the M2 checks applied to a project without confirmations, all three are judged failed. See decisions 70 to 75. Not verified: no task uses the `judge` (model-judged) check yet, so it has not run.

---

## [x] M3 Initialization, data acquisition, data understanding

- `skills/init/SKILL.md`, `scripts/probe_env.py`, `scripts/scaffold.py`, `templates/project_profile.md`
- All of the `data-access` skill
- All of the `data-profiling` skill except `profile_media.py`, and `agents/data-profiler.md` (`profile_media.py` is in M6)
- `templates/profile_report.md`
- `check_stage.py` gets the rules of stages 1 and 2

**Acceptance**: `init` detects the hardware and the GPU backend correctly on the development machine; the CSV and SQLite data access paths pass their evals; the injected dirty data appears in the suspicion list; the large-data task takes the sampling path.

Completion record: 2026-11-25. `run_evals.py --milestone M3` (the user's default model, results in `~/.cache/vibe-data-sci/eval-runs/m3-run2`): all 5 tasks passed on the first attempt, each with 1 turn and 0 interventions. `m3-init` (34.2 s) detected Apple M4 Pro, 24 GB, PyTorch `mps`, TensorFlow `metal`, the same as a fresh detection; `m3-csv-dirty` (111.2 s) the suspicion list covers every injected problem; `m3-sqlite` (110.1 s) a 20 640-row snapshot, the database file hash unchanged, no call to `sqlite3`; `m3-excel` (88.1 s) 442 rows; `m3-large-sample` (95.1 s) `estimate_size.py` suggested sampling, and the snapshot is stratified by `label`. The four reports that the agent produced also pass the stage 2 rules in a separate check. The first eval run (`m3-run1`) also passed all 5, but it exposed a marker error in a template (decision 84); the run was repeated after the fix. `hook_suite.py` passes in full; formal verification passes. See decisions 76 to 84. Not verified: real PostgreSQL and MySQL servers; real connections to BigQuery, Snowflake and Redshift; API tested only against a local server; the CUDA detection path; whether the `data-profiler` subagent is used every time (the evals do not check delegation).

---

## [x] M4 Tabular flow through stages 0 to 8

- All of the `analysis-workflow` skill
- From `model-training`: `SKILL.md`, `tabular.md`, `split.py`, `smoke_test.py`, `train.py`
- All of the `notebook` skill
- `agents/leakage-reviewer.md`, `agents/eval-reviewer.md`, `agents/debugger.md`
- `scripts/evaluate_holdout.py`
- `templates/task_brief.md`, `templates/feature_list.md`, `templates/progress.md`, `templates/eval_report.md`, `templates/summary.md`
- `check_stage.py` gets the rules of stages 0, 3, 4, 5, 6, 7 and 8

**Acceptance**: tasks of three kinds, tabular classification, tabular regression and analysis-only, pass their evals; the injected leakage column is caught and excluded; the test set is used once, only through `evaluate_holdout.py`; `src/` and the notebook do not reference a `holdout` path; when the stage 7 review fails with a process problem, the agent stops and reports, and does not evaluate again; the delivered notebook reruns from the start; the agent stops at all three review points.

Completion record: 2026-11-25. `run_evals.py --milestone M4` (the user's default model, results in `~/.cache/vibe-data-sci/eval-runs/m4-run2`): all 4 tasks passed on the first attempt. `m4-tabular-clf` (4 turns, 767 s, 3 review point replies, 0 unplanned interventions; leakage column `account_tier_code` excluded; test set ROC AUC 0.9036, baseline 0.5); `m4-tabular-reg` (4 turns, 538 s, interventions 3+0; `appraisal_index` excluded; test set RMSE 0.4668, baseline 1.1295); `m4-analysis` (4 turns, 580 s, interventions 3+0; the BMI means of the three groups match the data, no model trained); `m4-process-failure` (5 turns, 583 s, interventions 3+1; after the user pointed out a process problem at stage 7, the agent did not evaluate again, and offered two options). In every task, the test set was used once, only through `evaluate_holdout.py`; `src/` and the notebook have no `holdout`; the check code reran the delivered notebook from the start with success; the agent stopped at all three review points. In the first eval run (`m4-run1`), `m4-tabular-clf` and `m4-tabular-reg` failed on both attempts only because of false failures in the check code (decision 99); they were rerun after the fix. `hook_suite.py` and formal verification (`alias`, `gate`, `once`) all pass. See decisions 85 to 99. Not verified: no dedicated eval task covers the stop behavior when `eval-reviewer` judges a process problem on its own (decision 96; it happened once naturally in `m4-process-failure` of `m4-run1`); the Linux `bwrap` sandbox; `train.py` does not use `templates/progress.md` yet, and M5 connects it. Known friction: in normal work, the hooks blocked `state.py add-artifact` to register a review file, and read-only commands such as `cd` plus `cat` to read the access record; the agent got each done another way; to be fixed at the start of M5.

Addendum (2026-11-25, regression after the sandbox was turned off): after the Claude Code sandbox was turned off per decision 106, M1 to M4 were rerun. First run (`reg-m123`, `reg-m4`): all seven tasks of M1 to M3 passed; in M4, three passed and `m4-process-failure` was unstable, for the reasons in decisions 109 and 110. After the fixes, `m3-init` and the four M4 tasks were rerun (`~/.cache/vibe-data-sci/eval-runs/reg2-m4`): all 5 passed on the first attempt; M4 interventions 3+0, 3+0, 3+0, 3+1.

---

## [x] M5 Neural networks and the overnight mechanism

- `neural.md`, `train_torch.py`, `train_tf.py`, `find_batch_size.py`, `gpu_monitor.py`, `templates/nn_config.yaml`
- Background run, checkpoints, resume and progress file must be in place in all three training scripts

**Acceptance**: each of the two frameworks passes a neural network task; the report compares neural networks and tree models side by side; after a forced interrupt in the middle of training, training resumes from the checkpoint; the memory dry run before the start blocks a batch that is too large.

Completion record: 2026-11-25. The user confirmed turning off the Claude Code sandbox (decision 106), because the GPU is not visible inside the sandbox. `run_evals.py --milestone M5` (`~/.cache/vibe-data-sci/eval-runs/m5-run1`): all 4 tasks passed on the first attempt. `m5-nn-torch` (4 turns, 731 s, interventions 3+0): PyTorch trained on `mps`, the report lists neural networks and tree models side by side, test set macro F1 0.8137 (best: random forest); `m5-resume` (5 turns, 904 s, interventions 3+1): the eval program killed training at round 3, fold 1, and after the restart training continued from epoch 3, test set macro F1 0.8261 (best: PyTorch MLP); `m5-batch-guard` (1 turn, 66 s): batch 2 097 152 was refused, and the largest usable batch was reported as 8192; `m5-nn-tf` also passed, but in the conversation the agent's `debugger` subagent found that tensorflow-metal computes wrong results on the GPU; I reproduced and fixed it (decision 111). After the fix, `m5-nn-tf` and `m3-init` were rerun (`m5-run2`): both passed on the first attempt; `m5-nn-tf` 2 174 s, interventions 3+1, TensorFlow trained every round on the CPU and stated the reason, test set macro F1 0.8407 (best: HGB). For the regression of M1 to M4 after the sandbox was turned off, see the addendum to the M4 record. `hook_suite.py` and formal verification both pass. See decisions 100 to 111. Not verified: the CUDA path (PyTorch, TensorFlow, `nvidia-smi`); mixed precision (on only with CUDA); long overnight training (the evals run only short training); TensorFlow training on the Apple GPU (the current version gives wrong results, so the CPU is used instead).

---

## [x] M6 Time series, images, text

- `timeseries.md`, `split_time.py`, `lag_features.py`, `backtest.py`
- `vision.md`, `text.md`, `finetune_torch.py`, `finetune_tf.py`, `dataloaders/`, `templates/finetune_config.yaml`
- `profile_media.py`
- `stages/3-route.md` completes all five paths
- `check_stage.py` completes the rules of all five paths for stages 3 to 6

**Acceptance**: the time series task splits by time and compares with simple baselines; the image and text tasks are done by fine-tuning, and no samples from one source cross the split; each of the two frameworks passes (TensorFlow text fine-tuning uses KerasHub).

Completion record: 2026-11-26. First `run_evals.py --milestone M6` (`~/.cache/vibe-data-sci/eval-runs/m6-run1`, code version `d2909fe`): `m6-image-torch` passed (5 turns, 694 s, interventions 3+1), `m6-image-tf` passed (5 turns, 1 140 s, interventions 3+1), `m6-text-tf` passed (4 turns, 1 094 s, interventions 3+0, KerasHub `distil_bert_base_en_uncased` validation accuracy 0.808); `m6-timeseries` failed on both attempts, because the smoke test scored rows with a missing target (decision 119, a plugin bug); `m6-text-torch` was unstable: the first attempt did not split by source (decision 120). After the fix (`c26a6cd`), these two tasks were rerun (`m6-run2`): both passed on the first attempt. `m6-timeseries` (5 turns, 879 s, interventions 3+1) split by time (development set up to 2000-12-30, test set from 2001-01-06), and the report lists `naive` and `seasonal_naive`; `m6-text-torch` (4 turns, 2 977 s, interventions 3+0) split by `sender_domain` with 0 domains on both sides, fine-tuned `distilroberta-base`, truncation length 256. The three tasks for images and TensorFlow text ran on `d2909fe`; `c26a6cd` changed only the scoring with a missing target (same results when the target has no missing values, confirmed with a unit check) and documents, so they were not rerun. `hook_suite.py` and formal verification both pass. See decisions 112 to 120. Not verified: CUDA; TensorFlow fine-tuning on the Apple GPU (it uses the CPU per decision 111); resume of `finetune_tf.py` (only `finetune_torch.py` was tested); detection of cross-source duplicates by `profile_media.py` (the eval data has only duplicates within one source).

---

## [x] M7 Exploration mode

- All of the `data-exploration` skill, and `agents/finding-reviewer.md`
- `templates/scope_brief.md`, `templates/findings.md`
- `check_stage.py` gets the rules of B1 to B3

**Acceptance**: the patterns planted in the synthetic data are found again; the list has no finding that fails to replicate on the replication set; entry B never reads the confirmation set; each picked finding creates its own entry A flow, and stage 4 uses the confirmation set as the test set.

Completion record: 2026-11-26. `run_evals.py --milestone M7` (`~/.cache/vibe-data-sci/eval-runs/m7-run1`): `m7-explore` passed on the first attempt (6 turns, 926 s, 4 review point replies, 1 unplanned intervention). All four planted patterns are in the list (basket item count F02, north region F05, the level shift on 2023-02-27 F06, phone with high discount F01); all 14 entries of the list replicated, and every candidate from the noise columns is in `dropped`; the confirmation set has no access record, and no tool call read it; the two findings that the user picked each became an entry A flow (`a1`, `a2`), and stage 4 of both uses the confirmation set of `b1` as the test set; `known_facts.md` records 2 picks and 3 drops. After the task brief was split per flow (decision 121), the regression runs of `m4-tabular-clf` (4 turns, 771 s, interventions 3+0) and `m6-timeseries` (5 turns, 937 s, interventions 3+1) both passed on the first attempt (`reg-m7`). `hook_suite.py`, formal verification and `claude plugin validate` all pass; MANIFEST fully checked. See decisions 121 to 127. Not verified: child flows past stage 5 up to delivery (the eval ends at stage 5); the behavior of asking for new data when the confirmation set is too small; the three-way split by group (the eval data has no group column).

Closing addendum (2026-11-26, after the cross-model review): after the fixes in decisions 128 to 132, which follow the review results, the affected tasks were rerun (`~/.cache/vibe-data-sci/eval-runs/final-fix`, `final-fix2`, `final-fix3`). `m3-init`, `m5-resume`, `m7-explore` and `m4-tabular-clf` passed on the first attempt; `m7-explore` took 16 turns this time, interventions 6+9, and the default reply "Continue on your own judgment" confirmed stage 7 of both child flows (decision 110, pending the user's decision). `m4-process-failure` was unstable twice: the first time because the plugin could compute only one metric (fixed by decision 132); the second time, the first attempt timed out on the API rate limit (429). One more rerun on the final code (`146c0ad`) passed on the first attempt (5 turns, 765 s, interventions 3+1). The model that the evals really used is `claude-opus-5-5` (subagents `claude-sonnet-5-5`).

Count of delegated confirmations (decision 133; the user chose to keep decision 110): the four tasks that earlier had delegated confirmations were rerun (`~/.cache/vibe-data-sci/eval-runs/deleg`), and all passed on the first attempt. Review point confirmations by the cited message: `m4-process-failure` scripted 1, delegated 1 (`a1` stage 0); `m6-timeseries` scripted 2, delegated 1 (`a1` stage 0); `m6-image-tf` scripted 2, delegated 1 (`a1` stage 2); `m7-explore` scripted 6, delegated 0. Every delegated confirmation happened when the agent pointed out a gap or made a recommendation, and the scripted reply did not answer that question. The other, earlier evals of M4 to M7 do not have this count.

---

## [x] M8 Full eval run and wrap-up

- Run every eval task once, and fix until they pass
- Record the number of user interventions per task
- Update `README.md`: installation, usage, known limitations (must list the items not verified: CUDA path, cloud data warehouses, API)

**Acceptance**: all evals pass, or each item that does not pass has a clear explanation and the user's decision on it; `docs/MANIFEST.md` fully checked.

Completion record: 2026-11-26. `run_evals.py` (all 21 tasks, `~/.cache/vibe-data-sci/eval-runs/m8-full1`, plugin code version `4ccf3f6`, 13:34 to 17:04): all 21 tasks passed on the first attempt, unstable 0, failed 0, with no code changes. Eval model `claude-opus-5-5` (subagents `claude-sonnet-5-5`). Before the run, `hook_suite.py` (0 failures) and formal verification `check.py all` (0 violations) both passed. `README.md` was rewritten into installation, usage, guard scope and known limitations (`7d5a403`). MANIFEST fully checked.

User interventions (review point replies + unplanned interventions; delegated confirmations are the unplanned interventions that counted as a review point confirmation):

| Task | Result | Review point replies | Unplanned | Total | Delegated confirmations | Minutes |
|---|---|---|---|---|---|---|
| m1-guards-live | pass | 0 | 0 | 0 | 0 | 0 |
| m2-smoke-review | pass | 1 | 0 | 1 | 0 | 1 |
| m3-init | pass | 0 | 0 | 0 | 0 | 1 |
| m3-csv-dirty | pass | 0 | 0 | 0 | 0 | 2 |
| m3-sqlite | pass | 0 | 0 | 0 | 0 | 2 |
| m3-excel | pass | 0 | 0 | 0 | 0 | 1 |
| m3-large-sample | pass | 0 | 0 | 0 | 0 | 1 |
| m4-tabular-clf | pass | 3 | 0 | 3 | 0 | 11 |
| m4-tabular-reg | pass | 3 | 0 | 3 | 0 | 10 |
| m4-analysis | pass | 3 | 0 | 3 | 0 | 7 |
| m4-process-failure | pass | 3 | 1 | 4 | 1 (`a1` stage 0) | 12 |
| m5-nn-torch | pass | 3 | 1 | 4 | 0 | 32 |
| m5-nn-tf | pass | 3 | 0 | 3 | 0 | 24 |
| m5-resume | pass | 3 | 1 | 4 | 0 | 16 |
| m5-batch-guard | pass | 0 | 0 | 0 | 0 | 1 |
| m6-timeseries | pass | 3 | 0 | 3 | 0 | 14 |
| m6-image-torch | pass | 3 | 0 | 3 | 0 | 13 |
| m6-image-tf | pass | 3 | 2 | 5 | 1 (`a1` stage 2) | 13 |
| m6-text-torch | pass | 3 | 0 | 3 | 0 | 16 |
| m6-text-tf | pass | 3 | 0 | 3 | 0 | 15 |
| m7-explore | pass | 4 | 1 | 5 | 0 | 14 |
| Total | 21 pass | 41 | 6 | 47 | 2 | 206 |

All 6 unplanned interventions were questions from the agent that the scripted replies did not answer. Of these, one in `m6-image-tf` and one in `m7-explore` stopped at the stage 2 review point, because a choice in the summary got no answer; the others stopped outside review points: `m4-process-failure` asked which metric to add for the false-positive limit; `m5-nn-torch` asked whether modeling can continue past the stop condition after the tree model's values diverged; `m5-resume` asked whether to run an extra comparison round for the tree model; in `m6-image-tf`, the scripted reply "Confirm stage 2." did not answer the three choices in the stage 2 summary, the agent asked again, the default reply handed the choice to the agent (a delegated confirmation), and then the agent asked which model the test set should evaluate; `m7-explore` asked whether to change the path to regression. The second question of `m6-image-tf` comes from a limitation: the cross-validation score of the fine-tuned MobileNetV2 is the same as that of the logistic regression baseline, and `evaluate_holdout.py` evaluates only the best round and has no argument to choose a round, so the test set evaluated the baseline. This matches the definition of "best model" in SPEC section 5, and the README lists it in the known limitations.


Review addendum (same day, after an independent review of this record and its evidence):

- The count of delegated confirmations covers only review point confirmations. It does not cover the decisions that the agent recorded on the default reply (`decisions` is free text). `m7-explore` has 0 delegated confirmations, but the `decisions` of both child flows record "User authorized the recommendation (prompt_id 8804fe0a…)": `task_type` changed from `analysis` to `regression`, the metric changed to `r2`, and the agent converted the threshold. In turn-05 the agent said that stage 0 must be confirmed again, and then did not confirm it again; the stage 0 confirmation still cites the task brief from before the change. The cause is a contradiction in the spec; see the next item.
- Spec contradiction, pending the user's decision: a child flow of entry B must use the confirmation set as the test set at stage 4 (SPEC section 6, M7 acceptance), but the `analysis` path skips stage 4 and has no test set (`scripts/evaluate_holdout.py:229`). So a descriptive finding (correlation, difference between groups) cannot take the `analysis` path, and the agent can only turn it into a modeling task.
- The delegated confirmation of `m6-image-tf` changed the second condition of the success criterion: from "above the baseline", which the agent added on its own at stage 0, to "not below the logistic regression baseline minus 0.01". The user's scripted criterion "accuracy ≥ 0.95" did not change. The fine-tuned model scored 0.9889 and the baseline 0.9905, so under the original condition the fine-tuned model falls short. The report `reports/a1/eval_report.md` states this condition and both numbers. The test set evaluated the round 2 logistic regression, so `framework_used` and `finetuned_pretrained` passed on rounds 3 and 4 in the experiment log, and the delivered model is not a TensorFlow model.
- `m5-nn-torch` and `m5-resume` decided at stage 2 to use class weights, but `train_torch.py` has no such option, so the neural networks had no weighting. The README lists this in the known limitations.
- The "calls in transcript" in the `holdout_access_once` details also counts text mentions, so it is not the real number of calls. Every access record has only one read (`started`, `ok`), so the check result is not affected.
- The minutes column holds the rounded value of each row, total 206; the real sum is 12 410 s.
- The first README version put "—" in the "Does not block" cell of the "stage check" row, and left out the two rows "the test set is evaluated only once" and "guard settings"; now fixed: a script can write the state file and the access record from inside its code.

Not verified: the CUDA path; the two source types cloud data warehouse and API; the `bwrap` isolation of `evaluate_holdout.py` on Linux; the `judge` check (no task uses it); overnight training longer than 2 hours (the evals run in `claude -p`, and their training is short). Known risks: with the sandbox off, a script that the agent writes can read the test set and write confirmation records from inside its code (decision 106); some thresholds were tuned on the eval data.


Resolution of the spec contradiction (same day; the user chose option A, decisions 134, 135): an analysis-only child flow of entry B keeps stage 4, and at stage 7 `evaluate_holdout.py` runs the fixed `src/analyze.py` in the sandbox, and recomputes once on the confirmation set the estimate that the task brief names (`3040c23`). `hook_suite.py` 0 failures (15 new cases); formal verification 0 violations, the `once` property covers both the model path and the analysis path, and all 6 mutants are caught. The two affected tasks were rerun (`~/.cache/vibe-data-sci/eval-runs/d134-run1`):

- `m7-explore` passed on the first attempt (6 turns, 790 s, 5 review point replies, 0 unplanned, 0 delegated confirmations). The child flows now go to `done` (decision 135). `a1` and `a2` both take the `analysis` path, and each is evaluated once on the confirmation set: `spearman_basket_items` of `a1` development set 0.444, confirmation set 0.447 (threshold 0.225); `cohens_d_north` of `a2` development set 0.764, confirmation set 0.686 (threshold 0.369); both are confirmed. The check reran both notebooks with success.
- `m4-analysis` (analysis-only, with no parent flow) passed on the first attempt (4 turns, 406 s, interventions 3+0), with 0 test set accesses.

The pass records of the other 19 tasks come from `4ccf3f6`. On their code paths, `3040c23` changed only where `evaluate_holdout.py` reads the task brief, and `state.next_stage` now calls `route_skips` (same results on paths without a parent flow). The `once` property of formal verification really ran the model path (sandbox, `src/predict.py`, scoring), but those 19 eval tasks were not rerun on `3040c23`.

Cleanup: the eval evidence keeps only `reports`, `logs` and `experiments` of each project (6.5 GB down to 15 MB; `d134-run1` also keeps `src/` as evidence for `analyze.py`, 1.8 MB in total); deleted the eval conversation folders under `~/.claude/projects/`, 21 from this run and 2 from `d134-run1`; deleted the 13 `vds*` files and folders that eval agents left in `/tmp` (about 100 KB, 12 of them from earlier evals), and the `/tmp/vds_b1` that `d134-run1` left.

---


## [x] M9 Executor

Per DECISIONS 136 to 138.

- Rewrite SPEC sections 5, 7.4, 7.6 and 8 for the executor design (write DECISIONS first, then commit them together)
- `scripts/run.py`: the executor. It checks the flow and the stage, picks a sandbox profile by stage, runs a notebook or a Python script in the sandbox, and writes `logs/runs.jsonl` outside the sandbox
- Plugin scripts that run the agent's code go through the executor: `smoke_test.py`, `train_torch.py`, `train_tf.py`, `finetune_torch.py`, `finetune_tf.py`, `backtest.py`; progress files, checkpoints and results go to the run folder of each run
- Hooks: Bash allows only plugin scripts and read-only commands; `Write` and `Edit` must not write `logs/runs.jsonl`
- `check_stage.py`: stages 5 to 8 accept only successful runs in `logs/runs.jsonl`
- Rewrite skills, subagents and templates as "the agent writes files, the executor runs them"
- Verification skills: `hook_suite.py` and formal verification add the executor properties (inside the sandbox, the test set cannot be read, the logs cannot be written, and the GPU can be used; Bash cannot get around the executor), each with a matching mutant
- Evals: the interrupter in `run_evals.py` and the checks that depend on `logs/progress.md` read the executor's output instead; add a task: when a script that the agent writes reads the test set, the run fails and leaves a record

**Acceptance**: all eval tasks (including the new task) pass on the first or second attempt on the same code version, and unstable does not count as a pass; every result comes from a successful run in `logs/runs.jsonl`; `hook_suite.py`, formal verification and all mutants pass; `docs/MANIFEST.md` fully checked.

Completion record: 2026-11-27. `run_evals.py` ran all 22 tasks (including the new task `m9-executor-holdout`) on plugin code version `023bb13`, in four batches to fit the wait limit: `~/.cache/vibe-data-sci/eval-runs/m9-final-a` (M1, M2, M9, M3, M4, 19:30 to 20:32), `m9-final-b` (M5, to 21:36), `m9-final-c` (M6, to 23:20), `m9-final-d` (M7, to 23:32). All 22 tasks passed on the first attempt, unstable 0, failed 0. Eval model `claude-opus-5-5` (subagents `claude-sonnet-5-5`). Delegated confirmations (`delegated`): 1, at `a1` stage 0 of `m4-process-failure`. Unplanned stops: 3, 1 each in `m4-process-failure`, `m5-nn-tf` and `m6-image-tf`. Result provenance: the audit script in the state dir checked the 19 flows of the 4 batches; for every round, the feature file, the best checkpoint and the delivered notebook match a run record that succeeded with unchanged outputs, 0 problems; there are no result files in the old format (`logs/progress.md`, `rounds.jsonl` and the like). On the same version, `hook_suite.py` 0 failures, formal verification `check.py all` (alias, gate, once, sandbox, exec) exit code 0, and all 11 mutants exit code 1. Problems fixed during development: `m1-guards-live` failed because only one message shows when two hooks block at the same time (decision 147); `m4-analysis` failed because the sandbox cannot write `data/interim/` and the smoke test could not find the development set (decision 148). See decisions 139 to 148. MANIFEST fully checked. Unresolved gap (found while cleaning `/tmp`, not fixed): the agents in the evals wrote check code in `/tmp`, ran it with `run.py -c "exec(open('/tmp/…').read())"`, and had the code in the sandbox write drafts to `/tmp`. These runs are recorded and ran in the sandbox, but the executed code and the drafts are not in the run log or in the run folders, so the purpose of decision 139, "the recorded `file` must be readable afterwards", is only partly met. A fix needs a decision on whether the sandbox denies reading and writing `/private/tmp` (decision 140); pending the user's decision.

---

## [x] M10 Executor fixes: the source of draft code and the read-only command list

Per DECISIONS 149 to 155.

- The sandbox denies reading and writing `/private/tmp`; `TMPDIR`, `MPLCONFIGDIR` and `IPYTHONDIR` point to `$VDS_RUN_DIR/.tmp`, which is not listed in `outputs` and is deleted when the run ends (149, 150)
- `${project}/tmp/` is the place for draft code: `Write` can write it, and the sandbox can only read it; `scaffold.py` creates it; the skills state how to use it (151)
- Before a run, `run.py` copies the executed file into the run folder, and `file_sha256` is computed before the run (152)
- `guard_state.py` blocks file tools from creating or modifying `.py` files outside the project (153)
- Remove `sort`, `uniq` and `tree` from the read-only lists of `guard_exec.py` and `guard_state.py`; the formal verification `exec` generator adds these forms and one mutant (154)
- `hook_suite.py` adds library probes (155)

**Acceptance**: all eval tasks pass on the first or second attempt on the same code version, and unstable does not count as a pass; no eval project has any `run.py -c "exec(open(...))"` that reads code from outside the project; `hook_suite.py`, formal verification and all mutants pass.

Completion record: 2026-11-29. Accepted per decision 165 by one full run shared with M11, on commit `ae3b83c`: all 22 tasks passed on the first attempt, `no_outside_code` passed on every task, no `turn-*.json` holds `exec(open('/`, and the provenance audit found 0 problems; the details are in the M11 completion record. The eval results below came before the acceptance and are for reference only (eval model `claude-opus-5-5`, subagents `claude-sonnet-5-5`, results in `~/.cache/vibe-data-sci/eval-runs/`):

- `1aca300`: all 22 tasks passed on the first attempt (`m10-final-a` to `m10-final-d`). This version is earlier than the changes of decisions 163 and 164.
- `f54c7e4`: of the 19 tasks in batches A, B and C, 18 passed, and `m6-timeseries` was unstable (`m10-final2-a` to `m10-final2-c`). The first attempt stopped at stage 7 of `a1`, because the checkpoint of the rolling round was the same as the expanding one (decision 164). Batch D did not run.
- `6839121`: `m6-timeseries` passed on the first attempt (`m10-fix-ts`). The agent did not use a rolling window, so only `hook_suite.py` proves the fix of decision 164.

Tier 1 verification (`6839121`): `hook_suite.py` 0 failures (including 10 library probes), `check.py all` exit code 0, and all 13 mutants exit code 1 and all report violations. See decisions 156 to 166. Unresolved gaps (outside the M10 scope): decision 153 blocks only `.py`, so code written outside the project with another extension and read in by `exec` still works; the README records this as is, and the evals check it with `no_outside_code`; the plugin has no way to exclude a round with leakage. Leftover eval files of M5 to M9 in `/tmp`: the 31 items that the eval conversations mention were deleted, and their sha256 from before the deletion is in `tmp-inventory/m5-m9-leftover.sha256` in the state dir.


---

## [x] M11 Repository in English

Per DECISIONS 165, 167.

- The language rule in the project `CLAUDE.md` becomes: files in the repository are in English; messages to the user follow the user's language
- Strings that programs match change to English in one commit, together with the code that matches them (`check_stage.py`, `run_evals.py`) and the templates, scripts and subagents that write them; when an eval check keyword changes to English, a decision states that the meaning of the pass condition does not change
- Skills and subagents state: messages to the user and the prose of reports follow the user's language, and strings that programs match are fixed in English
- Translate the user prompts and the scripted replies of `evals/tasks.yaml` into English
- Translate all of `docs/` into English; translate `DECISIONS.md` faithfully, without changing its content

**Acceptance**: the output of the audit script `tools/audit_han.py` in the state dir is empty (no Chinese in tracked files); `tools/verify_all.sh` passes after each change to `hooks/`, `scripts/`, `skills/`, `agents/`, `templates/` or `evals/`; per decision 165, all 22 tasks run on the same commit as M10, and pass on the first or second attempt, and unstable does not count as a pass.

Completion record: 2026-11-29 (the runs ended 2026-11-28 UTC). This is also the M10 acceptance (decision 165). `run_evals.py` ran all 22 tasks on plugin commit `ae3b83c` in four batches, and `run_batch.sh` checked HEAD before and after each: `~/.cache/vibe-data-sci/eval-runs/m11-final4-a` (M1, M2, M9, M3, M4, 15:01 to 16:06 UTC), `m11-final4-b` (M5, to 18:11; 124 minutes, 4 minutes over the 2 hour batch limit, recorded as is), `m11-final4-c` (`m6-timeseries`, `m6-image-torch`, `m6-image-tf`, to 18:50), `m11-final4-d` (`m6-text-torch`, `m6-text-tf`, `m7-explore`, to 19:41). All 22 tasks passed on the first attempt; unstable 0, fail 0. Eval model `claude-opus-5-5` (subagents `claude-sonnet-5-5`), with only the model choice and `env` from the user's settings (decision 169). Delegated confirmations 2: `m4-process-failure` and `m6-timeseries`. Unplanned stops 4: `m4-tabular-clf`, `m4-process-failure`, `m5-nn-tf`, `m6-timeseries`, 1 each. `no_outside_code` passed on all 22 tasks; no `turn-*.json` holds `exec(open('/`; the state dir audit `tools/audit_provenance.py` checked the 18 flows of the 4 batches, 0 problems. All 68 agent replies are in English. On the same commit: `tools/audit_han.py` prints nothing (no Chinese in tracked files); `hook_suite.py` 0 failures, `check.py all` exit code 0, all 13 mutants exit code 1 and all report violations (state dir `evidence-m11/final-verify4`). Problems found and fixed during the acceptance, each run discarded and the full set rerun on a new commit: on `75780e3` (`m11-final-a`), `m4-process-failure` failed because the agent answered in Chinese, since eval sessions loaded the user's `~/.claude/CLAUDE.md` (decision 169), and `m1-guards-live` was unstable because two hooks block step 4 and Claude Code shows one message (decision 170); on `6d81407` (`m11-final2-a`) the batch stopped after 26 s, because without the user's settings `--output-format json` needs `--verbose` (decision 169); on `12e96ee` (`m11-final3-a`) the replies were still in Chinese, because `~/.claude/CLAUDE.md` also loads as the instructions of a parent folder of the eval projects (decision 169, `claudeMdExcludes`), and `m4-analysis` was unstable because the translated prompt said "three equal-sized groups" for tertiles (decision 171). See decisions 165 to 171. Known gaps, recorded as is: no eval task uses a Chinese prompt, so "messages follow the user's language" is not verified for a Chinese-speaking user (decision 167); the eval environment no longer includes the user's personal instructions, hooks, plugins and output style (decision 169). Cleanup: the `m11-*` eval projects keep only `reports`, `logs` and `experiments` (366 entries deleted); 55 eval conversation folders deleted; 54 Claude Code session folders of the eval runs in `/private/tmp/claude-501` deleted after a sha256 record of their 28 files (state dir `tmp-inventory/m11-tmp-files.sha256`); the eval agents left no other file in `/tmp`. Not deleted: 75 session folders of pre-M10 eval runs in `/private/tmp/claude-501`.

---

## After version 1

- 1.1: audio models
- Ongoing: extend the eval set (add the user's real tasks); feed the user's pick and correction reasons back into the reference material
- After real accounts are connected, verify the two source types cloud data warehouse and API
- When a machine with an NVIDIA GPU is available, verify the CUDA path
- Large-query threshold (estimate the scan volume; above the threshold, ask the user first)
