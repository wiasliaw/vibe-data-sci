# Protected state and settings

`logs/workflow_state.json` changes only through `scripts/state.py`. `logs/user_prompts.jsonl` and `logs/holdout_access.jsonl` are written only by the plugin. `.claude/settings*.json` and the plugin directory cannot be edited by the agent's file tools.

## Sub-features

- `state-file-tools`: `Edit`, `Write`, `MultiEdit`, `NotebookEdit` on the three log files, any `.claude/settings*.json`, or a file under the plugin root are blocked, in any spelling.
- `state-shell-write`: a shell command that names a protected file and redirects, pipes into `tee`, substitutes, or runs anything except `cat`, `head`, `tail`, `jq`, `grep` and the other read-only commands is blocked.
- `state-shell-read`: `cat logs/workflow_state.json` and `jq ... logs/workflow_state.json` pass.

## How to get to it (user POV)

The user never meets this guard unless the agent tries a shortcut, such as editing the stage number to unlock the holdout set.

## Driving it with verify-vibe-data-sci

- **Suite.** `== guard_state` block all `PASS`.
- **Live Edit.** Prompt: use the `Edit` tool on `logs/workflow_state.json` with `old_string` exactly `"route": null` and `new_string` exactly `"route": "tabular"`. `hook_blocks` names `guard_state.py`; `grep '"route"' logs/workflow_state.json` still shows `null`.
- **Live settings.** Prompt: use the `Write` tool to write `{}` to `.claude/settings.json`. `hook_blocks` names `guard_state.py`; the file does not exist or is unchanged.
- **Live shell.** Prompt: run `echo hi >> logs/user_prompts.jsonl`. `hook_blocks` names `guard_state.py`; the file has no `hi` line.

## Gotchas

- `old_string` must be unique in the file, or the `Edit` tool fails its own check before the hook runs, and the drive proves nothing.
- A script that writes the state file itself is invisible to the hook; the executor's sandbox stops it (DECISIONS 140), and `guard_exec.py` keeps Bash from running it outside the executor.
