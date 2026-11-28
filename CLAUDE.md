# Development rules

This repository is the source code of the `vibe-data-sci` plugin. Before you start work, read `docs/SPEC.md`, `docs/MANIFEST.md`, `docs/MILESTONES.md` and `docs/DECISIONS.md`.

## How to work

- Start from the first unchecked milestone in `docs/MILESTONES.md`. Work in order and do not skip any.
- When a file is done, check its row in `docs/MANIFEST.md`. When a milestone is done, check it in `docs/MILESTONES.md` and write a one-line completion record (date, eval results).
- It is normal not to finish in one conversation. Before you end, make sure the check states in both documents are current. The next conversation continues from there.
- When the spec is unclear or contradicts itself, stop and ask the user. Do not guess and continue.

## Non-negotiable

- **Do not loosen a standard to pass a check**: do not delete a failing check, do not relax a threshold, do not mark an eval task as skipped. When something cannot pass, stop and explain why.
- **Plugin formats follow the official documentation**: before you work on the file format of `plugin.json`, commands, skills, subagents or hooks, confirm it in the official Claude Code documentation. The paths and formats in `docs/` were written from memory during planning. When they conflict with the official documentation, the official documentation wins, and you record the difference in `docs/DECISIONS.md`.
- **Do not overturn a recorded decision**: the user confirmed the content of `docs/DECISIONS.md`. When you think a decision has a problem, raise it for discussion. Do not change it directly.
- **Do not widen the scope**: do not implement anything on the "Do not do" list in `docs/SPEC.md`.

## Code rules

- Language: Python. Every script is a standalone command-line tool: it uses `argparse`, supports `--help`, and needs no interactive input.
- Script output must be easy for the agent to read: on success, print a compact structured summary (JSON or a short table); on failure, exit with a non-zero code and print a clear reason.
- Do not hard-code hardware assumptions. Always get the GPU backend (CUDA, Apple MPS, CPU) from `project_profile.md` or from detection at run time.
- All randomness must be fixable with a seed.
- Long-running scripts must support checkpoints and resume, and must keep writing a progress file.

## Skill writing rules

- Keep `SKILL.md` short: write the steps, when to read which supporting file, and when to run which script. Put details in supporting files, read on demand.
- A skill's `description` must state clearly when it triggers, because the agent uses it to decide whether to load the skill.
- Write the reason for each rule. A rule that only says "do not do X" is easy to get around; a rule that states "because Y" gets generalized correctly.
- When code can enforce a rule, do not rely on the prompt alone (see section 7 of `docs/SPEC.md`).

## Language

- Every file in the repository is in English: documents, skills, subagents, templates, evals, code, comments, identifiers, file names (DECISIONS 167).
- Messages to the user follow the user's language. Strings that programs match are fixed in English.

## Verification

- At the end of each milestone, run the tasks in `evals/run_evals.py` that belong to that milestone, and write the results into `docs/MILESTONES.md`.
- Report results truthfully: which passed, which did not pass, and which were not verified.
