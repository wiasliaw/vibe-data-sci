#!/usr/bin/env python3
"""Create the vibe-data-sci project structure and the sandbox settings.

Creates the folders of SPEC section 9, logs/workflow_state.json from the
template, the empty prompt and holdout-access logs, a .gitignore entry for the
holdout set, and merges the guard settings into .claude/settings.json.

Idempotent: existing files are never overwritten; settings are merged (arrays
gain missing entries, other keys are kept). Run it again after the plugin moves
(an update changes its install path) so the excluded command paths follow.

What the settings do (SPEC 7.4, DECISIONS 48-50, 76):
  sandbox.enabled true, allowUnsandboxedCommands false
  filesystem.denyRead  ./data/holdout             Bash and its children cannot read the holdout set
  filesystem.denyWrite ./data/holdout, ./data/raw, the state file, the prompt log, the access log
  excludedCommands     the plugin's own trusted scripts that must write those paths or reach a database
  permissions.allow    the same commands, so they do not prompt outside bypassPermissions mode

Usage: scaffold.py [--project DIR] [--python PY] [--dry-run]
--python defaults to the interpreter recorded in project_profile.md.
Prints a JSON summary of what was created or changed. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import state  # noqa: E402

DIRS = ["data/raw", "data/interim", "data/holdout", "notebooks", "src", "experiments", "checkpoints", "reports", "logs"]


def profile_python(project: Path) -> str | None:
    p = project / "project_profile.md"
    if not p.exists():
        return None
    m = re.search(r'"executable":\s*"([^"]+)"', p.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def trusted_commands(py: str) -> list[str]:
    root = str(PLUGIN_ROOT)
    return [
        f"python3 {root}/scripts/state.py *",
        f"python3 {root}/scripts/scaffold.py *",
        f"python3 {root}/scripts/check_stage.py *",
        f"{py} {root}/scripts/evaluate_holdout.py *",
        f"{py} {root}/skills/data-access/scripts/snapshot.py *",
        f"{py} {root}/skills/data-access/scripts/estimate_size.py *",
        f"{py} {root}/skills/model-training/scripts/split.py *",
        f"{py} {root}/skills/model-training/scripts/split_time.py *",
        f"{py} {root}/skills/data-exploration/scripts/scan.py *",
        f"{py} {root}/skills/data-exploration/scripts/replicate.py *",
    ]


def guard_settings(py: str) -> dict:
    cmds = trusted_commands(py)
    return {
        "sandbox": {
            "enabled": True,
            "allowUnsandboxedCommands": False,
            "filesystem": {
                "denyRead": ["./data/holdout"],
                "denyWrite": ["./data/holdout", "./data/raw", f"./{state.STATE_REL}", f"./{state.PROMPTS_REL}", f"./{state.ACCESS_REL}"],
            },
            "excludedCommands": cmds,
        },
        "permissions": {"allow": [f"Bash({c})" for c in cmds]},
    }


def merge(dst: dict, src: dict, changes: list[str], path: str = "") -> None:
    for k, v in src.items():
        here = f"{path}.{k}" if path else k
        if isinstance(v, dict):
            if not isinstance(dst.get(k), dict):
                dst[k] = {}
                changes.append(f"set {here}")
            merge(dst[k], v, changes, here)
        elif isinstance(v, list):
            cur = dst.get(k)
            if not isinstance(cur, list):
                dst[k] = list(v)
                changes.append(f"set {here}")
                continue
            for item in v:
                if item not in cur:
                    cur.append(item)
                    changes.append(f"add {here}: {item}")
        elif dst.get(k) != v:
            changes.append(f"set {here} = {json.dumps(v)} (was {json.dumps(dst.get(k))})")
            dst[k] = v


def main() -> int:
    ap = argparse.ArgumentParser(description="Create the project structure and merge the sandbox settings.")
    ap.add_argument("--project", default=".", help="project root (default: cwd)")
    ap.add_argument("--python", help="project interpreter (default: the one in project_profile.md)")
    ap.add_argument("--dry-run", action="store_true", help="report what would change and write nothing")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    py = a.python or profile_python(project)
    if not py:
        print(json.dumps({"error": "no project interpreter: run probe_env.py --write first or pass --python"}))
        return 1
    created, changed = [], []
    for d in DIRS:
        p = project / d
        if not p.exists():
            created.append(d + "/")
            if not a.dry_run:
                p.mkdir(parents=True)
    for rel, content in ((state.STATE_REL, None), (state.PROMPTS_REL, ""), (state.ACCESS_REL, "")):
        p = project / rel
        if not p.exists():
            created.append(rel)
            if not a.dry_run:
                if content is None:
                    shutil.copy(PLUGIN_ROOT / "templates/workflow_state.json", p)
                else:
                    p.write_text(content)
    gi = project / ".gitignore"
    lines = gi.read_text().splitlines() if gi.exists() else []
    if "data/holdout/" not in lines:
        changed.append(".gitignore: add data/holdout/")
        if not a.dry_run:
            gi.write_text("\n".join(lines + ["# vibe-data-sci: the sealed holdout set never enters git", "data/holdout/"]) + "\n")
    sp = project / ".claude/settings.json"
    try:
        settings = json.loads(sp.read_text()) if sp.exists() else {}
    except json.JSONDecodeError as e:
        print(json.dumps({"error": f"{sp} is not valid JSON ({e}); fix it by hand, then run again"}))
        return 1
    changes: list[str] = []
    merge(settings, guard_settings(py), changes)
    if changes and not a.dry_run:
        sp.parent.mkdir(exist_ok=True)
        try:
            sp.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
        except PermissionError as e:
            print(json.dumps({"error": f"cannot write {sp}: {e}. The sandbox protects this file; "
                              "run this command again so it matches the excludedCommands entry, or apply the changes by hand.",
                              "changes": changes}, ensure_ascii=False))
            return 1
    print(json.dumps({"project": str(project), "python": py, "created": created,
                      "changed": changed + [f".claude/settings.json: {c}" for c in changes],
                      "dry_run": a.dry_run}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
