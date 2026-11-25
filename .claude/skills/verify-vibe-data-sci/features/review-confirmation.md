# Review confirmation

At review stages (entry A: 0, 2, 7; entry B: B1, B3) the flow passes only with a confirmation that cites a user message recorded after the stage began.

## Sub-features

- `confirm-record`: `hooks/log_prompt.py` appends every prompt to `logs/user_prompts.jsonl` with the `prompt_id` from Claude Code and prints that id as context.
- `confirm-source`: prompts that start with `<task-notification>` are recorded with `source: "system"` and cannot confirm.
- `confirm-cite`: `state.py confirm --flow <id> --prompt-id <pid> --decision <text>` rejects an unknown id, a `system` record, and a record older than the stage.

## How to get to it (user POV)

The agent stops at a review point with a one-page summary. The user replies. The agent cites that reply's `prompt_id` in `state.py confirm`, then advances.

## Driving it with verify-vibe-data-sci

- **Live record.** `live.py ... --name prompt-id` with a prompt that ends "Tell me the prompt_id that vibe-data-sci recorded for this message". `new_prompt_records[0].prompt_id` equals the id in the reply, with `source` `user`.
- **Live system record.** Prompt the agent to start a background subagent that replies `PONG` and wait for it. `logs/user_prompts.jsonl` gains a record with `source` `system` whose prompt starts with `<task-notification>`.
- **Suite.** Cases `unrecorded prompt_id rejected`, `prompt before stage start rejected`, `system prompt rejected`, `old prompt cannot confirm stage 2`.

## Gotchas

- `/loop` iterations and messages from other sessions also fire `UserPromptSubmit`, and their text format is not verified (DECISIONS 60). They are recorded as `user`.
