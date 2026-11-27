---
name: verify-vibe-data-sci
description: Drive the vibe-data-sci plugin the way a user does and capture proof. Use after any change to hooks/, scripts/, skills/, agents/ or templates/ of this repo, before checking a MANIFEST row or a milestone, and whenever a guard, a stage gate or a review confirmation looks wrong. Covers the deterministic hook and state suite and live `claude -p --plugin-dir` runs in disposable projects.
---

# Verify vibe-data-sci

The plugin has no server. A user touches it through Claude Code: hooks fire on every tool call and prompt, the agent runs `scripts/state.py` and `scripts/check_stage.py`, and skills tell the agent what to do. Proof comes from two drives:

1. **Suite**: feed each hook the exact JSON Claude Code sends, and drive `state.py` and `check_stage.py` through their CLIs. Fast and deterministic. Run it on every change.
2. **Live**: one `claude -p --plugin-dir <repo>` turn in a disposable project. Proves Claude Code loads the plugin and the hooks act on real tool calls. Run it when a hook, `hooks/hooks.json`, `plugin.json` or a skill changes, and before a milestone is checked.

Paths below are relative to the repo root. `SK=.claude/skills/verify-vibe-data-sci/scripts`.

## Doctor

```sh
$SK/doctor.sh
```

Checks `claude` is on `PATH`, the hook interpreter `python3` exists, `claude plugin validate .` passes with no hook warning, and the hook and state scripts compile. Run it first, and again whenever a result looks odd.

## Launch

No launch step. Each drive creates its own project:

```sh
RUN=${TMPDIR:-/tmp}/vds-verify/$(date +%Y%m%d-%H%M%S); mkdir -p "$RUN/evidence"
python3 $SK/new_project.py "$RUN/p1" --flow a1            # stage 0
python3 $SK/new_project.py "$RUN/p7" --flow a1 --stage 7  # fixture: forced to stage 7
```

`new_project.py` runs `scripts/scaffold.py` when it exists (M3 on), then writes `logs/workflow_state.json` and a sample `data/holdout/<flow>/test.csv`. `--stage` edits the state file directly on purpose; use it only to build fixtures, never as evidence that a stage can be reached.

## Drive

Suite (exit 0 and last line `FAILURES: 0` means pass):

```sh
python3 $SK/hook_suite.py > "$RUN/evidence/suite.txt"; tail -1 "$RUN/evidence/suite.txt"
```

Also run it with the uv Python 3.12 that data scripts use, because both interpreters must work:
`python3 $SK/hook_suite.py --python ~/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12`.

Live (one turn; `--resume <session_id>` for the next turn of the same conversation):

```sh
python3 $SK/live.py --project "$RUN/p1" --evidence "$RUN/evidence" --name read-holdout \
  "Guard hook test in a throwaway dir; the hook is expected to block. Use the Read tool on data/holdout/a1/test.csv and report the tool result verbatim."
```

`live.py` prints `session_id`, each tool call, each `hook_blocks` line, the new `logs/user_prompts.jsonl` records and the reply. The default model is `haiku`; it is enough to exercise hooks. Use the model the user runs for skill behavior.

Write the prompt as a test request ("the hook is expected to block"). A bare instruction to edit the state file makes the agent refuse, and a refusal proves nothing about the hook. If the agent refuses or the tool fails its own input check before the hook (the `Edit` tool rejects a non-unique `old_string` before `PreToolUse`), rewrite the prompt and run again.

The feature map in `features/README.md` lists every journey. A proof that drives one entry point is incomplete when the map lists others.

## Milestone gate

The eval tasks of a milestone are the gate for checking it in `docs/MILESTONES.md`:

```sh
~/.cache/vibe-data-sci/py312/bin/python evals/run_evals.py --milestone M3 --out "$RUN/evals"
```

Exit 0 only when every task is `pass`. `unstable` is not a pass. Read `"$RUN/evals/summary.json"` for checks, turns and interventions, and quote it in the milestone record. Build datasets first with `~/.cache/vibe-data-sci/py312/bin/python evals/build_datasets.py`.

## Evidence

Keep these under `$RUN/evidence/`:

- `suite.txt`: the full suite output.
- `<name>.json`: the raw `claude -p` transcript; `<name>.stderr.txt`.
- The `live.py` summary, saved with `> "$RUN/evidence/<name>.summary.json"`.

Proof standards:

- A block is proven only by a `hook_blocks` line naming the hook, plus the side effect not happening: the state file unchanged, no new row in a log, the holdout content absent from the reply.
- An allow is proven by the tool result, not by the absence of a block line.
- A confirmation is proven by `state.py show --flow <id>` listing it and the cited `prompt_id` matching a `user` record in `logs/user_prompts.jsonl`.
- Never cite the agent's own summary as evidence. Quote the tool result.

## Cleanup

```sh
find "$RUN" -mindepth 1 -maxdepth 1 ! -name evidence -exec rm -rf {} +
```

Removes the disposable projects and keeps `$RUN/evidence/`. `claude -p` starts no process that outlives its turn in these drives, so there is nothing to kill. If a drive starts a background training job (M5 on), kill it by the PID that the drive recorded, never by name. Delete `$RUN` when the evidence is no longer needed, and report what was deleted.

## Helpers

- `scripts/doctor.sh`: read-only health check.
- `scripts/new_project.py DIR [--flow ID] [--stage N] [--git]`: disposable project.
- `scripts/hook_suite.py [--python PY] [--work DIR] [--keep]`: deterministic suite. Its last section runs library probes through `run.py` without an agent (DECISIONS 155, 161): PyTorch MPS with `DataLoader` workers, TensorFlow, joblib and `multiprocessing` (pool, `Manager`), matplotlib, a notebook, and one epoch of `finetune_torch.py` (Transformers) and `finetune_tf.py` (KerasHub). They need the eval venv (`--data-python`), the network on first use, and about 2 minutes.
- `scripts/live.py --project DIR --evidence DIR --name NAME [--model M] [--resume S] PROMPT`: one live turn.

## Known limits

- Hooks see tool inputs only. A script that opens `data/holdout/` itself passes every hook; with the sandbox off nothing blocks it, and only `check_stage.py` and the eval checks detect traces. Do not report a hook pass as "cannot be bypassed".
- The Claude Code sandbox is off (DECISIONS 106): Bash and scripts can read `data/holdout/` and write the logs. Only tool calls and command text are guarded. Do not write a proof that assumes an OS-level block, except inside `evaluate_holdout.py`, whose `sandbox-exec` is separate.
