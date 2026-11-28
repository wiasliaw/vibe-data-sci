# Independent reviewers

`leakage-reviewer` (stage 5) and `eval-reviewer` (stage 7) write `reports/<flow>/leakage_review.md` and `eval_review.md`. Only they can: `guard_state.py` checks `agent_type`.

## Sub-features

- `rev-verdict`: the first line starting with `Verdict:` is the verdict; `check_stage.py` reads it.
- `rev-owner`: Write or Edit of a verdict file by anyone else is blocked; shell commands may only read it.
- `rev-fresh`: a verdict older than the files it reviewed does not count.

## How to get to it (user POV)

Automatic in stages 5 and 7.

## Driving it with verify-vibe-data-sci

- **Suite.** Cases `main agent Write leakage_review blocked` through `Bash read of a verdict allowed`.
- **Evals.** In any M4 transcript, each verdict Write has a `parent_tool_use_id` of an `Agent` call with the matching `subagent_type`.

## Gotchas

- The eval-reviewer can fail a run for a process problem the user did not mention (seen in `m4-process-failure`, run 1: success criterion without precision). That is correct behavior.
