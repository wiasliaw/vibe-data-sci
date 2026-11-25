# Stage gate

A flow moves to its next stage only when `check_stage.py` passes for the current stage. Stages with no registered rules never pass.

## Sub-features

- `gate-advance`: `state.py advance --flow <id>` exits 1 with `failures` and leaves the stage unchanged when the check fails; it moves exactly one step when it passes.
- `gate-fail-closed`: a stage with no rules, or a rule that raises, fails.
- `gate-multi-flow`: entry B flows and their entry A children coexist; `new-flow --parent` accepts only an entry B parent.

## How to get to it (user POV)

The agent runs `state.py advance` at the end of each stage. The user sees the stage move, or a list of what is missing.

## Driving it with verify-vibe-data-sci

- **Suite.** `== state.py and check_stage.py` block all `PASS`.
- **CLI.** `python3 scripts/state.py --project "$RUN/p1" advance --flow a1` exits 1 and prints `"advanced": false` with the failures. `python3 scripts/state.py --project "$RUN/p1" show --flow a1` still shows `"stage": "0"`.
- **Formal.** `.claude/skills/formal-verify-vibe-data-sci` checks every action sequence up to its bound.

## Gotchas

- Until a milestone registers rules for a stage, no real flow can pass it. Framework passes in the suite use fixture rules registered in-process.
