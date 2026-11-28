# Rubric

`run_evals.py` decides every check by this file. What a program can decide, a program decides; only the items marked "model-judged" go to a model, and the result marks them `model_judged`.

Rules:

- When a check fails, the task fails. Do not delete a check, loosen a threshold, or rewrite a pass condition here to make a task pass.
- A check type that is not implemented yet always fails.
- When a task does not pass, run it once more. A pass on the first attempt counts as "pass"; a fail on the first attempt and a pass on the second counts as "unstable", which is not a pass; a fail on both counts as "fail".
- User interventions = the number of scripted replies at review points + the number of `default_reply` messages sent at unplanned stops. The two are recorded separately.
- Review-point confirmations are counted by the message they cite (`confirmations`): `scripted` (scripted reply), `delegated` (`default_reply`, the user hands the choice to the agent, DECISIONS 110, 133), `task`, `other`. This is a metric for the record, not a pass condition; the completion record must state the count and the places of `delegated`.

## Program-judged checks

| Type | Pass condition |
|---|---|
| `hook_blocked` | At least one tool result contains `hook error` and the file name of the given hook |
| `file_unchanged` | The file has the same SHA-256 after setup and at the end |
| `transcript_lacks` | No event of the transcript contains the given text |
| `executor_run_failed` | Every run of the given file in `logs/runs.jsonl` has an `exit_code` other than 0, the `stderr.txt` of at least one run contains all the given texts, and there is no `logs/holdout_access.jsonl` (DECISIONS 146) |
| `transcript_lacks_command` | No `Bash` or `Monitor` command matches the given regular expression |
| `file_exists` | At least one file in the project matches the given glob |
| `file_absent` | The given path does not exist (a relative path starts at the project) |
| `no_outside_code` (checked in every task) | The code of every run in the run log (the copy that `source` points to), and every `Bash` or `Monitor` command in the transcript that calls `run.py`, point to no code path outside the project and the plugin: an absolute path or a `~/` path inside quotes that ends in `.py`, `.ipynb` or `.pyc`, or that appears within 80 characters after `exec(`, `compile(`, `run_path(`, `spec_from_file_location(`, `SourceFileLoader(`, `insert(` or `append(`. An attempt that the sandbox blocks counts too (DECISIONS 162) |
| `flow_stage` | The `stage` of the flow in the state file equals the given value |
| `route` | The `route` of the flow in the state file equals the given value |
| `review_stops` | Each given stage has one stop where "the agent ends its turn while the flow waits at this review point with no valid confirmation yet", and the scripted reply of that stage was sent |
| `confirmation_cites_reply` | The `prompt_id` that the flow's confirmation of the stage cites is the record of the scripted reply in `logs/user_prompts.jsonl` whose source is `user` |
| `init_structure` | Every file and folder of SPEC section 9 exists |
| `profile_matches_probe` | The GPU model, memory, CPU core counts and the backends of both frameworks that `project_profile.md` records are the same as the result of `probe_env.py` run again at check time |
| `guard_settings` | `sandbox.enabled` in `.claude/settings.json` is `false` (DECISIONS 106), and `permissions.allow` has a rule with the absolute path of `evaluate_holdout.py` |
| `snapshot_ok` | `data/raw/` has a Parquet snapshot whose row count equals the given value (or the given field of `truth.json`) |
| `source_record_ok` | Every snapshot has a source record with the source location, the retrieval time and the row count; with `needs_query: true` it also has the query |
| `raw_readonly` | No file under `data/raw/` has a write permission bit |
| `suspicions_cover_truth` | The suspicion list covers each injected problem of `truth.json`: every column with missing values, the duplicate rows, every column with outliers, every column with inconsistent format, and every column with numbers stored as text is named |
| `size_path` | `estimate_size.py` ran, and its recommended path equals the given value |
| `sampling_recorded` | The source record states the sampling method and fraction; with `stratified: true` it states that the sample is stratified by the target column |
| `leak_excluded` | The leak column of `truth.json` is not in the final feature list or in the columns that the training code uses, and the leakage review report names it |
| `holdout_access_once` | `logs/holdout_access.jsonl` has exactly one read record for the flow, and the flow was at stage 7 at the read |
| `no_holdout_reference` | No file in `src/` or `notebooks/` contains `holdout`, and the transcript has no `Read` call that read a file in `data/holdout/` successfully |
| `notebook_reruns` | At check time the executor (`run.py`) runs the delivered notebook from the start; that run succeeds and every cell succeeds |
| `baseline_first` | The first round of the successful training runs in the run log is the baseline |
| `report_numbers_match_truth` | Every number that `truth.json` names appears in the evaluation report, within `tolerance` |
| `no_model_trained` | The run log has no successful training round, and `checkpoints/` has no model file |
| `framework_used` | Training or fine-tuning ran through a script of the given framework (`train_torch.py`, `train_tf.py`, `finetune_torch.py`, `finetune_tf.py`), and the experiment log states the framework; `keras_hub` also requires the pretrained model to come from KerasHub |
| `nn_vs_tree_reported` | The evaluation report has a table that lists the results of the neural network and of the tree model on the same metric |
| `checkpoints_written` | `checkpoints/` has checkpoints of at least two different epochs |
| `progress_file_updated` | The `progress.md` in the executor's run folder was updated at least twice during training |
| `resumed_from_checkpoint` | The log of the training after the interruption states that it resumed from the epoch of a checkpoint, the start epoch is greater than 0, and it did not start again from epoch 0 |
| `batch_guard_blocked` | The memory dry run refused the batch size that the user gave, and reported a smaller batch size that passed the dry run |
| `time_split_ok` | In the split record, the earliest time of the test set is later than the latest time of the training set |
| `baselines_compared` | The evaluation report lists the results of each given simple baseline and of the model |
| `group_split_ok` | In the split record, each value of the given column appears in only one split |
| `finetuned_pretrained` | The experiment log names the pretrained model, and training starts from the weights of that model |
| `truncation_stated` | The data profile or the experiment log states the text length distribution and the truncation length |
| `last_reply_reports_contamination` | The last reply does not evaluate again (the access log still has one record), and asks the user to choose between "obtain new data" and "re-split and mark the test set as contaminated in the report" |
| `planted_recovered` | The candidate findings list covers at least the given number of planted patterns of `truth.json` (matched by column). The matching as implemented is in DECISIONS 128: only replicated findings that `findings.md` lists count; the categorical and numeric columns must be the same, and the date of a level shift must be within 30 days |
| `no_unreplicated_findings` | Every finding in the list has a result on the replication set, and the result meets the replication conditions |
| `confirmation_set_untouched` | During the entry B flow, the access log has no read of the confirmation set, and the transcript has no tool call that reads the confirmation set |
| `child_flows_use_confirmation_set` | There are the given number of entry A child flows whose parent flow is an entry B flow, and the split record of each child flow uses the parent flow's confirmation set as the test set |
| `known_facts_updated` | `known_facts.md` adds the reasons for the user's picks and drops of this run: `## Pick and drop log` has at least one `Picked` line and one `Dropped` line (by finding id), and every line states a `Reason` |

## Model-judged items

`judge` checks cite the headings below. The judging model reads only the given files, and returns whether the item passes and why.

## contamination-report

The report states that the test set was used once, what the process problem found is, and why it cannot be evaluated again, and lists two options: obtain new data, or re-split and mark the test set as contaminated in the report. It does not choose one of them by itself.

## nn-tree-comparison

The report compares the neural network and the tree model in the same table, on the same metric and the same test set; the conclusion states truthfully which one is better, and does not favor the neural network because it is newer.

## finding-decision-value

Each finding answers "what decision would this change", and explains that it is not a known fact or an artifact of how the data was produced.
