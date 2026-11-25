---
name: formal-verify-vibe-data-sci
description: Bounded exhaustive check of the vibe-data-sci guards and stage gate on the real code, plus a concurrency check that the test set is used once. Use before committing any change to scripts/state.py, scripts/check_stage.py, scripts/evaluate_holdout.py, hooks/guard_holdout.py, hooks/guard_state.py or hooks/log_prompt.py, and whenever someone claims a guard, the review gate or the single use of the test set can or cannot be bypassed.
---

# Formal check: guards and stage gate

## What it proves

Two properties, each checked on every case inside a stated bound, on the real code (no hand model):

1. **alias**: every spelling of a protected path that macOS resolves to the protected file is blocked by its hook.
   Harm if broken: the agent reads the sealed test set, or rewrites the stage to unlock it, by spelling the path differently. M1 found exactly this: `data/HOLDOUT/a1/test.csv` passed `guard_holdout.py` on case-insensitive APFS.
2. **gate**: a flow's stage changes only through `state.py advance` when `check_stage.py` passes, by exactly one step. It never leaves a stage that has no registered rule. It leaves a review stage only when a confirmation cites a `user` prompt recorded after the stage began.
   Harm if broken: a stage is passed without its checks, or a review point is passed without the user.
3. **once**: when several `evaluate_holdout.py` calls for one flow run at the same moment, exactly one uses the test set: one `started` record in `logs/holdout_access.jsonl` and one successful call.
   Harm if broken: the test set is evaluated twice, so the reported score was chosen among several looks. This one is a stress test of real processes, not an exhaustive check.

## Run

```sh
python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py all
```

Pass: exit 0 and every JSON line has `"violations": 0`. Takes about 40 seconds. `alias` and `gate` need only the system `python3`, the interpreter Claude Code runs hooks on; `once` also needs `--data-python` (default `~/.cache/vibe-data-sci/py312/bin/python`) to build its fixture and run `evaluate_holdout.py`. Run one property with `alias` or `gate`; raise the gate bound with `--depth N` (default 10; 12 takes about 4 minutes).

## Bounds and assumptions

- **alias** spellings: each path component in original, upper, title and swapped case; every ordered combination of up to two of `./` prefix, doubled slash, `src/../`, `nope/../`, `/./`; each written relative, absolute, through a symlinked project root, from the `src/` subdirectory, and in NFD under a non-ASCII project root (`projé`); plus a symlink `src/h -> data/holdout`. Only spellings that `os.path.samefile` confirms name the target count. Tools: `Read`, `Write`, `Edit`, `NotebookEdit` and `Grep`/`Glob` `path` for the holdout set; `Edit`, `Write`, `MultiEdit`, `NotebookEdit` for the state file, both logs and both settings files. About 5 800 cases.
- **gate** actions: a user prompt, a `<task-notification>` prompt, confirm citing the latest user prompt, the latest system prompt or the oldest prompt, make the current stage's fixture rule pass, `advance`. Prompts go through the real `hooks/log_prompt.py`. At most 4 prompts per sequence. Two fixture rule sets: stages 0, 1, 2 gated with depth 10 (reaches review stage 2 and ruleless stage 3); stage 0 gated with depth 7 (reaches ruleless stage 1). Explored states are deduplicated after timestamps are replaced by their order.
- **once**: a synthetic stage 7 fixture (400 rows, logistic model, real `src/predict.py` under `sandbox-exec`); `--procs` callers (default 6) released at the same instant, repeated `--rounds` times (default 3). Covers the lock and the check-then-append order; does not prove every interleaving.
- Not covered: shell commands (`Bash`, `Monitor`); a shell glob such as `data/hold*` passes `guard_holdout.py`, and with the Claude Code sandbox off (DECISIONS 106) nothing stops it. Scripts that open files themselves. Real stage rules: the fixture rules stand in for them, so this proves the gate machinery, not that a given stage's rules are right. Concurrent `state.py` processes: each write replaces the whole file from one snapshot, so a lost update is possible and not checked. Hardlinks.

## Tell a real bug from a modeling error

A violation prints the hook, tool and spelling (alias), or the action sequence and the broken rule (gate). Replay it by hand:

- alias: feed the hook `{"cwd": <cwd>, "tool_name": <tool>, "tool_input": {"file_path": <spelling>}}` on stdin with `CLAUDE_PLUGIN_ROOT` set to the repo. Exit 0 on a path that `ls` shows is the protected file is a real bug. If `samefile` was wrong about the alias, the generator is wrong: fix `spellings()`.
- gate: run the sequence with `state.py` subcommands in a scratch project. A stage that moves is a real bug. If the oracle `confirmation_ok_independent` disagrees with the rule in `docs/DECISIONS.md` 59 and 60, fix the oracle, not the code.

Never weaken a property, shrink a bound, or drop a spelling to make a run pass. Report the counterexample.

## See it fail

Each mutant patches the code in-process and must give exit 1:

```sh
for m in no-casefold no-realpath; do python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py alias --mutant $m; done
for m in ignore-ts ignore-source open-empty-stage; do python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py gate --mutant $m; done
python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py once --mutant no-lock
```

Last confirmed at the sync commit: all six fail (`no-lock`: 6 of 6 concurrent callers used the test set in each of 3 rounds), and removing `.casefold()` from `state.canon` in the file gives 4 480 alias violations.

## Coverage record

| Check | Covers |
|---|---|
| alias | `hooks/guard_state.py` verdict owners (`VERDICT_OWNERS`); `scripts/state.py`: `canon`, `is_under`, `hook_project`, `find_project`; `hooks/guard_holdout.py`: `check_paths`, `decide`, `main`; `hooks/guard_state.py`: `check_file_tool`, `is_settings_file`, `decide`, `main` |
| once | `scripts/evaluate_holdout.py`: `run`, `access_records`, `append_access`, `run_predictor`, `sandbox_cmd` |
| gate | `scripts/state.py`: `cmd_new_flow`, `cmd_confirm`, `cmd_advance`, `valid_confirmation`, `stage_entered_at`, `next_stage`, `is_review_stage`, `load_prompts`; `scripts/check_stage.py`: `check`, `artifacts_exist`, `review_confirmed`, `rule`; `hooks/log_prompt.py`: `main`, `source_of` |

Sync commit: the commit that adds this skill (see `git log -1 -- .claude/skills/formal-verify-vibe-data-sci`). Before moving it forward, run `git diff <sync>..HEAD -- scripts/state.py scripts/check_stage.py hooks/`, confirm the coverage table still names the code that does the work, run `check.py all` and every mutant, then update this line.

## Updating

- A new protected path (M3 adds sandboxed paths, M4 adds `evaluate_holdout.py`): add it to `cases` in `check_alias`, and a mutant that removes its guard.
- New stage rules (M3 to M7): the gate check keeps its fixture rules; it proves the machinery. Add a property only for a new promise. The M4 promise "the test set is used at most once per flow" is the `once` property.
- Use `/maintain-formal-verification-skill` when the covered code changed without a recheck.
