#!/usr/bin/env python3
"""PreToolUse hook: block direct writes to the state file and to guard settings.

- Edit, Write, MultiEdit, NotebookEdit: blocked on logs/workflow_state.json,
  logs/user_prompts.jsonl, logs/holdout_access.jsonl, logs/runs.jsonl, any
  .claude/settings*.json, run output dirs (experiments/<flow>/runs/), checkpoints/,
  and anything under the plugin directory (DECISIONS 143: results come only from
  executor runs); also any .py file outside the project (DECISIONS 153: code the
  executor runs must be a project file its run record names). M0 showed that
  Edit can turn the sandbox off in .claude/settings.json (DECISIONS 50).
- Bash, Monitor, PowerShell: a command that names one of the protected log files
  or a .claude/settings file is blocked unless every segment is a read-only
  command (cat, head, jq, ...) with no redirect. scripts/state.py never needs
  the file name on its command line, so it is not affected.

The hook cannot see a script that opens the file on its own; that gap is
documented, not claimed closed. Exit 0 allows, exit 2 blocks.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
import unicodedata
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import run as executor  # noqa: E402
import state  # noqa: E402

SHELL_TOOLS = {"Bash", "Monitor", "PowerShell"}
# Review verdicts may be written only by the reviewer that owns them (SPEC 7.3: review by an agent
# that did not build the work). Hook input carries agent_type inside subagents (DECISIONS 47).
VERDICT_OWNERS = {"leakage_review.md": "leakage-reviewer", "eval_review.md": "eval-reviewer", "finding_review.md": "finding-reviewer"}
VERDICT_NAMES = re.compile(r"(leakage|eval|finding)_review\.md", re.IGNORECASE)
FILE_WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PROTECTED_LOGS = (state.STATE_REL, state.PROMPTS_REL, state.ACCESS_REL, executor.RUNS_REL)
PROTECTED_NAMES = re.compile(
    r"workflow_state\.json|user_prompts\.jsonl|holdout_access\.jsonl|runs\.jsonl|\.claude/settings[\w.-]*\.json",
    re.IGNORECASE,
)
READ_ONLY_CMDS = {"cat", "head", "tail", "less", "more", "wc", "jq", "grep", "rg", "ls", "stat", "file", "diff",
                  "cd", "echo", "printf", "cut", "column", "tr", "nl", "true", "pwd"}  # no sort, uniq: they write (DECISIONS 154)
SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|&\n]")


def block(msg: str) -> None:
    print(f"vibe-data-sci guard_state: {msg}", file=sys.stderr)
    sys.exit(2)


def is_settings_file(p: str) -> bool:
    parent, name = os.path.split(p)
    return os.path.basename(parent) == ".claude" and name.startswith("settings") and name.endswith(".json")


def check_file_tool(tool: str, ti: dict, cwd: str, project: Path, hook_agent_type: str | None = None) -> None:
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(raw, str) or not raw:
        return
    p = state.canon(raw, cwd)
    for rel in PROTECTED_LOGS:
        if p == state.canon(project / rel):
            how = "scripts/state.py" if rel == state.STATE_REL else "the plugin's hooks and scripts"
            block(f"{tool} on {rel} is not allowed; only {how} write this file")
    name = os.path.basename(p)
    if name in VERDICT_OWNERS and os.path.basename(os.path.dirname(os.path.dirname(p))) == "reports":
        owner = VERDICT_OWNERS[name]
        agent = str(hook_agent_type or "")
        if agent.split(":")[-1] != owner:
            block(f"{tool} on {raw} is not allowed here; only the {owner} subagent writes this verdict, "
                  "so the review stays independent of the work it reviews")
    rel = os.path.relpath(p, state.canon(project))
    parts = rel.split(os.sep)
    if parts[0] == "checkpoints" or (len(parts) > 2 and parts[0] == "experiments" and parts[2] == "runs"):
        block(f"{tool} on {raw} is not allowed; checkpoints and run outputs are written only by executor runs "
              "(scripts/run.py), so every result traces to a recorded run")
    if is_settings_file(p):
        block(f"{tool} on {raw} is not allowed; .claude/settings*.json holds the hook and permission settings")
    if state.is_under(p, state.canon(PLUGIN_ROOT)):
        block(f"{tool} on {raw} is not allowed; the plugin directory is read-only during a run")
    if p.endswith(".py") and not state.is_under(p, state.canon(project)):
        block(f"{tool} on {raw} is not allowed; Python files go inside the project (drafts in tmp/, the pipeline in src/), "
              "so the run record names the code that ran (DECISIONS 151, 153)")


def check_shell(cmd: str) -> None:
    text = unicodedata.normalize("NFC", cmd)
    if VERDICT_NAMES.search(text) and not PROTECTED_NAMES.search(text):
        # Verdict files: the same read-only allowance as the protected logs.
        pass
    elif not PROTECTED_NAMES.search(text):
        return
    harmless = re.sub(r"\s*(2>&1|[12]?>\s*/dev/null)", " ", cmd)
    if re.search(r">|\btee\b|`|\$\(", harmless):
        block("the command names a protected file and contains a redirect or substitution; use scripts/state.py")
    for seg in SEGMENT_SPLIT.split(cmd):
        seg = seg.strip()
        if not seg:
            continue
        try:
            toks = shlex.split(seg)
        except ValueError:
            block("the command names a protected file and cannot be parsed")
        word = os.path.basename(toks[0]) if toks else ""
        if word in READ_ONLY_CMDS and "-i" not in toks and "--in-place" not in toks:
            continue
        # A lone call of the plugin's state.py may name a verdict file (add-artifact only stats it).
        if word.startswith("python") and len(toks) > 1 and state.canon(toks[1]) == state.canon(PLUGIN_ROOT / "scripts/state.py") \
                and not PROTECTED_NAMES.search(seg):
            continue
        block(
            f"'{word}' on a protected file is not allowed. Review verdicts are written only by their reviewer subagent; "
            "logs/workflow_state.json changes only through "
            "scripts/state.py; user_prompts.jsonl and holdout_access.jsonl are written by the plugin; "
            ".claude/settings*.json holds the guard settings."
        )


def decide(hook: dict, project: Path) -> None:
    tool = hook.get("tool_name", "")
    ti = hook.get("tool_input") or {}
    if tool in FILE_WRITE_TOOLS:
        check_file_tool(tool, ti, hook.get("cwd") or str(project), project, hook.get("agent_type"))
    elif tool in SHELL_TOOLS:
        check_shell(str(ti.get("command", "")))


def main() -> None:
    try:
        hook = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)
    project = state.hook_project(hook)
    if project is None:
        sys.exit(0)  # not a vibe-data-sci project
    try:
        decide(hook, project)
    except SystemExit:
        raise
    except Exception as e:  # fail closed inside a project
        block(f"internal error, blocking to stay safe: {type(e).__name__}: {e}")
    sys.exit(0)


if __name__ == "__main__":
    main()
