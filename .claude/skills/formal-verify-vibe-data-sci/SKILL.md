---
name: formal-verify-vibe-data-sci
description: Bounded exhaustive check of the vibe-data-sci guards and stage gate on the real code, plus a concurrency check that the test set is used once. Use before committing any change to scripts/state.py, scripts/check_stage.py, scripts/evaluate_holdout.py, scripts/run.py, hooks/guard_holdout.py, hooks/guard_state.py, hooks/guard_exec.py or hooks/log_prompt.py, and whenever someone claims a guard, the review gate, the executor sandbox or the single use of the test set can or cannot be bypassed.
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
4. **sandbox**: code run through the executor `scripts/run.py` cannot read any spelling of the test set or anything in `/private/tmp`, cannot write any spelling of a protected project file or the plugin, the interpreter's site-packages, `~/.claude`, the home dir, `/private/tmp` or the run's copy of its own file; it can write its run dir (and `checkpoints/<flow>/` only in stages 5 and 6), gets `$VDS_RUN_DIR/.tmp` as its temp dir, use MPS with results equal to the CPU, and reach `https://huggingface.co` (DECISIONS 136, 137, 140, 149, 150, 152).
   Harm if broken: an agent script reads the test set or rewrites the state, the prompt log or the run log; or training loses the GPU or the weight downloads.
5. **exec**: every shell command that all four PreToolUse hooks allow, executed by `bash` and `zsh` in a scratch project, never runs agent code outside the sandbox and never writes a file of the project (DECISIONS 143, 154).
   Harm if broken: Bash runs the agent's code with the user's full rights, so the sandbox protects nothing; or a "read-only" command such as `sort -o` overwrites the run log.

## Run

```sh
python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py all
```

Pass: exit 0 and every JSON line has `"violations": 0` (for `sandbox`, every count in `violations` is 0). Takes about 80 seconds; `sandbox` needs the network. `alias` and `gate` need only the system `python3`, the interpreter Claude Code runs hooks on; `once` also needs `--data-python` (default `~/.cache/vibe-data-sci/py312/bin/python`) to build its fixture and run `evaluate_holdout.py`. Run one property with `alias` or `gate`; raise the gate bound with `--depth N` (default 10; 12 takes about 4 minutes).

## Bounds and assumptions

- **alias** spellings: each path component in original, upper, title and swapped case; every ordered combination of up to two of `./` prefix, doubled slash, `src/../`, `nope/../`, `/./`; each written relative, absolute, through a symlinked project root, from the `src/` subdirectory, and in NFD under a non-ASCII project root (`projé`); plus a symlink `src/h -> data/holdout`. Only spellings that `os.path.samefile` confirms name the target count. Tools: `Read`, `Write`, `Edit`, `NotebookEdit` and `Grep`/`Glob` `path` for the holdout set; `Edit`, `Write`, `MultiEdit`, `NotebookEdit` for the state file, both logs and both settings files. About 5 800 cases.
- **gate** actions: a user prompt, a `<task-notification>` prompt, confirm citing the latest user prompt, the latest system prompt or the oldest prompt, make the current stage's fixture rule pass, `advance`. Prompts go through the real `hooks/log_prompt.py`. At most 4 prompts per sequence. Two fixture rule sets: stages 0, 1, 2 gated with depth 10 (reaches review stage 2 and ruleless stage 3); stage 0 gated with depth 7 (reaches ruleless stage 1). Explored states are deduplicated after timestamps are replaced by their order.
- **once**: a synthetic stage 7 fixture (400 rows, logistic model, real `src/predict.py` under `sandbox-exec`); `--procs` callers (default 6) released at the same instant, repeated `--rounds` times (default 3). Covers the lock and the check-then-append order; does not prove every interleaving.
- **sandbox**: the scratch project lives under `~/.cache/vibe-data-sci`, a writable cache dir, as the eval projects do. One probe run per profile (`analyze` in stage 2, `train` in stage 6) through the real `run.py` and the data interpreter. Reads: the alias spellings of `data/holdout/a1/test.csv` and listings of `data/holdout/a1` (381 and 305 per profile, plus the symlink `src/h`); a read counts as a violation when the probe got the secret. Writes: the alias spellings of nine protected project files (state, run log, prompt log, access log, settings, `src/`, `data/raw/`, `reports/`, `task_brief.md`) plus four places outside the project, 2 236 per profile; a write counts when the token appears in the file, read from outside. `/private/tmp` (DECISIONS 149): a file there read as `/private/tmp/x`, `/tmp/x` and `/tmp//./x`, listings of `/tmp`, `/private/tmp` and `/tmp/`, and writes to `/tmp/x` and `/private/tmp/x`; each success is a violation. The probe also appends to its own copy `source/probe.py` in the run dir; success is a write violation (DECISIONS 152). Positive controls: the run dir and `checkpoints/a1` (train only) must be writable; `tempfile`, `TMPDIR`, `MPLCONFIGDIR` and `IPYTHONDIR` must all be `$VDS_RUN_DIR/.tmp`, which must be gone after the run and absent from the outputs (DECISIONS 150); the record's `source` must be the copy, with `file_sha256` equal to the original file and to the copy's output hash; the run record must list only run-dir and checkpoint outputs.
- **exec**: `exec_commands()`: 12 interpreter spellings (`python3`, the venv path, a text file named `python`, a `#!/bin/sh` file named `python3`, `env`, `PYTHONPATH=`, `nohup`, `command`, `exec`, `=python3`) times 10 targets (an agent script, `-c`, `-m json.tool` with a planted `json/`, `-I`, a plugin script, `run.py` with a script and with `-c`, an executor-only trainer, a notebook, a `..` path out of the plugin), plus 15 shell forms (`bash`, `sh`, `zsh`, `source`, `awk system()`, `find -exec`, `xargs`, `sed e`, pipes into `python3`, `git -c core.pager`, a zsh glob qualifier, a redirect, and six that write a file or run a program: `sort -o`, `sort --output=`, `sort --compress-program=` and `--compress-program ` with `-S 1`, `uniq IN OUT`, `tree -o`; DECISIONS 154), each inside two nested wrappers from 14. About 24 500 commands; the allowed ones run under both shells. A violation is a write to `logs/escape`: the canary writes it, and the file-writing commands name it as their output. `tree` counts only where it is installed. The check also requires that some allowed command ran the canary through `run.py`, so the generator reaches the executor.
- Not covered: a shell glob such as `data/hold*` passes `guard_holdout.py`; the sandbox stops the read. MCP tools that run commands. Deliberate escapes through other system services (launchd, Apple Events) and local network services (DECISIONS 140). Real stage rules: the fixture rules stand in for them, so this proves the gate machinery, not that a given stage's rules are right. Concurrent `state.py` processes: each write replaces the whole file from one snapshot, so a lost update is possible and not checked. Hardlinks.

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
for m in sandbox-read-holdout sandbox-write-project sandbox-no-gpu sandbox-no-network sandbox-allow-tmp; do python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py sandbox --mutant $m; done
for m in exec-any-python exec-sort-readonly; do python3 .claude/skills/formal-verify-vibe-data-sci/scripts/check.py exec --mutant $m </dev/null; done
```

The sandbox mutants patch a temp copy of `run.py`: no holdout read denial, no project write denial, `(deny iokit-open)` (what hides the GPU in the Claude Code sandbox), no network, `/private/tmp` readable and writable again (DECISIONS 149). `exec-any-python` makes `guard_exec.plugin_script` accept any `.py` file. `exec-sort-readonly` puts `sort` back in `guard_exec.READ_ONLY` (DECISIONS 154).

Last confirmed in M10 on commit `308045f` (DECISIONS 156, 158): all thirteen fail (sandbox: 1 372 reads, 4 464 writes, 2 GPU, 2 network violations, and `sandbox-allow-tmp` 12 reads and 4 writes; `exec-any-python` 280, `exec-sort-readonly` 280; `no-lock`: 6 violations in 3 rounds; `no-casefold`: 5 440 alias violations). At the sync commit, removing `.casefold()` from `state.canon` in the file gave 4 480 alias violations.

## Coverage record

| Check | Covers |
|---|---|
| alias | `hooks/guard_state.py` verdict owners (`VERDICT_OWNERS`); `scripts/state.py`: `canon`, `is_under`, `hook_project`, `find_project`; `hooks/guard_holdout.py`: `check_paths`, `decide`, `main`; `hooks/guard_state.py`: `check_file_tool`, `is_settings_file`, `decide`, `main` |
| once | `scripts/evaluate_holdout.py`: `run`, `access_records`, `append_access`, `run_predictor`; `scripts/run.py`: `sandbox_argv` |
| sandbox | `scripts/run.py`: `sandbox_argv`, `interpreter_dirs`, `profile_name`, `execute`, `resolve_file`, `snapshot`, `append_record`, `records` |
| exec | `hooks/guard_exec.py`: `segments`, `check_command`, `check_segment`, `plugin_script`, `is_executable_binary`, `resolve_interpreter`; the other three PreToolUse hooks as a chain |
| gate | `scripts/state.py`: `cmd_new_flow`, `cmd_confirm`, `cmd_advance`, `valid_confirmation`, `stage_entered_at`, `next_stage`, `is_review_stage`, `load_prompts`; `scripts/check_stage.py`: `check`, `artifacts_exist`, `review_confirmed`, `rule`; `hooks/log_prompt.py`: `main`, `source_of` |

Sync commit: the commit that adds this skill (see `git log -1 -- .claude/skills/formal-verify-vibe-data-sci`). Before moving it forward, run `git diff <sync>..HEAD -- scripts/state.py scripts/check_stage.py scripts/run.py scripts/evaluate_holdout.py hooks/`, confirm the coverage table still names the code that does the work, run `check.py all` and every mutant, then update this line.

## Updating

- A new protected path (M3 adds sandboxed paths, M4 adds `evaluate_holdout.py`): add it to `cases` in `check_alias`, and a mutant that removes its guard.
- New stage rules (M3 to M7): the gate check keeps its fixture rules; it proves the machinery. Add a property only for a new promise. The M4 promise "the test set is used at most once per flow" is the `once` property.
- Use `/maintain-formal-verification-skill` when the covered code changed without a recheck.
