#!/usr/bin/env python3
"""UserPromptSubmit hook: append each prompt to logs/user_prompts.jsonl.

The prompt_id comes from the hook input that Claude Code provides (DECISIONS 51);
the hook never makes one up. scripts/state.py accepts a review confirmation only
when it cites a prompt_id recorded here after the stage began.

UserPromptSubmit also fires for prompts that Claude Code submits by itself, such
as a background task reporting back. Those records get a source other than
"user" and cannot confirm a review point.

The record is written before Claude sees the prompt. Plain stdout reaches Claude
as context, so the prompt_id is printed for the agent to cite. This hook never
blocks a prompt: on any error it exits 0 without writing.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import state  # noqa: E402


def source_of(prompt: str) -> str:
    head = prompt.lstrip()
    for prefix in state.NON_USER_PROMPT_PREFIXES:
        if head.startswith(prefix):
            return "system"
    return "user"


def main() -> int:
    try:
        hook = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    project = state.hook_project(hook)
    if project is None:
        return 0
    prompt = str(hook.get("prompt", ""))
    pid = hook.get("prompt_id")
    rec = {
        "ts": state.now_iso(),
        "prompt_id": pid,
        "session_id": hook.get("session_id"),
        "source": source_of(prompt),
        "prompt": prompt,
    }
    path = project / state.PROMPTS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if pid and rec["source"] == "user":
        print(f"vibe-data-sci recorded this user message as prompt_id {pid}. "
              "A review-point confirmation that this message gives cites this prompt_id.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"vibe-data-sci log_prompt error: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(0)
