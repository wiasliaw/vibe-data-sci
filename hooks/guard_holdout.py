#!/usr/bin/env python3
"""PreToolUse hook: block direct tool access to data/holdout/.

Layer 1 of the holdout rule (SPEC 7.4). The hook sees only tool inputs, so it
cannot see paths that a script opens on its own. With the Claude Code sandbox
off (DECISIONS 106), only evaluate_holdout.py and check_stage.py limit that. The only allowed reference is a lone invocation of
the plugin's scripts/evaluate_holdout.py for a flow in stage 7.

Exit 0 allows, exit 2 blocks (stderr is the reason shown to Claude).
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
import state  # noqa: E402

SHELL_TOOLS = {"Bash", "Monitor", "PowerShell"}
# Tools whose inputs are text for a model or a person, not file access.
TEXT_TOOLS = {"Agent", "Task", "AskUserQuestion", "TodoWrite", "SendMessage", "ExitPlanMode", "WebSearch", "WebFetch"}
PATH_FIELDS = ("file_path", "path", "notebook_path")
HOLDOUT_WORD = re.compile(r"holdout", re.IGNORECASE)
SHELL_META = re.compile(r"[;&|<>`$\n\\(){}]")


def block(msg: str) -> None:
    print(f"vibe-data-sci guard_holdout: {msg}", file=sys.stderr)
    sys.exit(2)


def evaluate_invocation(cmd: str, project: Path) -> str | None:
    """If `cmd` is a lone evaluate_holdout.py call, return its --flow value, else None."""
    if SHELL_META.search(cmd):
        return None
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return None
    target = state.canon(PLUGIN_ROOT / "scripts" / "evaluate_holdout.py")
    if len(argv) < 2 or state.canon(argv[1]) != target:
        return None
    if not Path(argv[0]).name.startswith("python"):
        return None
    for i, tok in enumerate(argv):
        if tok == "--flow" and i + 1 < len(argv):
            return argv[i + 1]
        if tok.startswith("--flow="):
            return tok.split("=", 1)[1]
    return None


ACCESS_LOG_NAME = re.compile(r"logs/holdout_access\.jsonl", re.IGNORECASE)


def check_shell(cmd: str, project: Path) -> None:
    text = unicodedata.normalize("NFC", cmd)
    # The access log is not the test set; reading it is how reviewers check the single use.
    # Direct writes to it are blocked by guard_state.py.
    if not HOLDOUT_WORD.search(ACCESS_LOG_NAME.sub("", text)):
        return
    flow_id = evaluate_invocation(cmd, project)
    if flow_id is None:
        block(
            "the command references the holdout set. Before stage 7 nothing may read data/holdout/; "
            "in stage 7 the only allowed command is a lone call of the plugin's scripts/evaluate_holdout.py "
            "with --flow, without pipes, redirects, or chained commands."
        )
    try:
        flow = state.get_flow(state.load_state(project), flow_id)
    except state.StateError as e:
        block(f"cannot verify the stage for evaluate_holdout.py: {e}")
    if flow["stage"] != "7":
        block(f"evaluate_holdout.py runs only in stage 7; flow {flow_id} is in stage {flow['stage']}")


def check_paths(tool: str, ti: dict, cwd: str, holdout: str) -> None:
    for key in PATH_FIELDS:
        v = ti.get(key)
        if isinstance(v, str) and v:
            p = state.canon(v, cwd)
            if state.is_under(p, holdout):
                block(f"{tool} on {v} is inside data/holdout/; the holdout set is sealed until stage 7")
            # A content search rooted above the holdout set would read it.
            if tool == "Grep" and state.is_under(holdout, p):
                block(f"Grep on {v} would search data/holdout/; pass a narrower path such as src/ or data/interim/")
    if tool == "Grep" and not ti.get("path") and state.is_under(holdout, state.canon(cwd)):
        block("Grep without a path searches the whole project, including data/holdout/; pass a narrower path")
    pattern = ti.get("pattern") if tool == "Glob" else ti.get("glob") if tool == "Grep" else None
    if isinstance(pattern, str) and HOLDOUT_WORD.search(unicodedata.normalize("NFC", pattern)):
        block(f"{tool} pattern {pattern!r} targets data/holdout/")


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def decide(hook: dict, project: Path) -> None:
    tool = hook.get("tool_name", "")
    ti = hook.get("tool_input") or {}
    cwd = hook.get("cwd") or str(project)
    holdout = state.canon(project / state.HOLDOUT_REL)
    if tool in TEXT_TOOLS:
        return
    if tool in SHELL_TOOLS:
        check_shell(str(ti.get("command", "")), project)
        return
    check_paths(tool, ti, cwd, holdout)
    known = {"Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "NotebookRead", "Glob", "Grep", "LS"}
    if tool not in known:
        # Unknown tools, MCP tools included: any string naming the holdout set blocks.
        for s in strings(ti):
            if HOLDOUT_WORD.search(unicodedata.normalize("NFC", s)):
                block(f"{tool} input references the holdout set")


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
