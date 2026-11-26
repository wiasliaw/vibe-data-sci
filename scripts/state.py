#!/usr/bin/env python3
"""Read and write logs/workflow_state.json, the single source of truth for flow progress.

This is the only supported writer of the state file. Hooks import the read-only
helpers below. Standard library only, because hooks run on the system python3.

Subcommands print one JSON object on success and exit 0. On failure they print a
JSON object with an "error" key and exit 1.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

STATE_REL = "logs/workflow_state.json"
PROMPTS_REL = "logs/user_prompts.jsonl"
ACCESS_REL = "logs/holdout_access.jsonl"
HOLDOUT_REL = "data/holdout"
PROFILE_REL = "project_profile.md"

SCHEMA_VERSION = 1

STAGES = {
    "A": ["0", "1", "2", "3", "4", "5", "6", "7", "8", "done"],
    "B": ["B1", "B2", "B3", "done"],
}
REVIEW_STAGES = {
    "A": {"0", "2", "7"},
    "B": {"B1", "B3"},
}
ROUTES = ("analysis", "tabular", "timeseries", "image", "text")
# Stages a route skips on its way to "done". Filled per route as later milestones define them.
ROUTE_SKIPS: dict[str, set[str]] = {
    # SPEC 5: pure analysis goes cleaning -> computation -> stage 7. No holdout set, no modeling loop.
    "analysis": {"4", "6"},
}
# A flow picked in entry B tests on the parent's confirmation set, so it keeps stage 4 (DECISIONS 134).
CHILD_ROUTE_SKIPS: dict[str, set[str]] = {"analysis": {"6"}}


def route_skips(flow: dict) -> set[str]:
    table = CHILD_ROUTE_SKIPS if flow.get("parent") else {}
    route = flow.get("route") or ""
    return table.get(route, ROUTE_SKIPS.get(route, set()))


def confirms_on_parent(flow: dict) -> bool:
    """An analysis flow picked in entry B: it recomputes its estimate on the confirmation set (DECISIONS 134)."""
    return flow.get("route") == "analysis" and bool(flow.get("parent"))

# Prompts that Claude Code submits on its own, not typed by the user.
# UserPromptSubmit also fires for these (hooks reference, "UserPromptSubmit").
NON_USER_PROMPT_PREFIXES = ("<task-notification>",)


class StateError(Exception):
    pass


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="microseconds")


def canon(p: str | os.PathLike, cwd: str | os.PathLike | None = None) -> str:
    """Comparable form of a path: absolute, symlinks resolved, NFC, case-folded.

    macOS APFS is case-insensitive and normalization-insensitive by default, so
    data/HOLDOUT and data/holdout name the same directory. Folding both sides
    errs toward a match, which is the safe side for a guard.
    """
    q = Path(os.path.expanduser(str(p)))
    if not q.is_absolute():
        q = Path(cwd or os.getcwd()) / q
    return unicodedata.normalize("NFC", os.path.realpath(q)).casefold()


def is_under(p: str, root: str) -> bool:
    """True when canon path `p` is `root` or inside it. Both must come from canon()."""
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


def find_project(start: str | os.PathLike | None = None) -> Path | None:
    """Return the nearest ancestor of `start` that holds a vibe-data-sci project, or None.

    A project is a directory with logs/workflow_state.json or project_profile.md.
    """
    here = Path(start or os.getcwd()).resolve()
    for d in (here, *here.parents):
        if (d / STATE_REL).is_file() or (d / PROFILE_REL).is_file():
            return d
    return None


def hook_project(hook_input: dict) -> Path | None:
    """Project root for a hook: CLAUDE_PROJECT_DIR first, then the hook's cwd."""
    for cand in (os.environ.get("CLAUDE_PROJECT_DIR"), hook_input.get("cwd")):
        if cand:
            p = find_project(cand)
            if p is not None:
                return p
    return None


def load_state(project: Path) -> dict:
    path = project / STATE_REL
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StateError(f"state file missing: {path}")
    except json.JSONDecodeError as e:
        raise StateError(f"state file is not valid JSON: {path}: {e}")
    if not isinstance(data, dict) or not isinstance(data.get("flows"), dict):
        raise StateError(f"state file has no 'flows' object: {path}")
    return data


def save_state(project: Path, data: dict) -> None:
    path = project / STATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".workflow_state.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def load_prompts(project: Path) -> dict[str, dict]:
    path = project / PROMPTS_REL
    out: dict[str, dict] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        pid = rec.get("prompt_id")
        # Keep the first record of each prompt_id. A background-task notification can arrive
        # with the prompt_id of the user message being processed; it must not replace that
        # user record (measured in m6-run1/m6-image-tf, DECISIONS 129).
        if pid and pid not in out:
            out[pid] = rec
    return out


BRIEF_REL = "task_brief.md"


def read_block(path: Path, tag: str) -> dict | None:
    """The JSON between <!-- <tag>:begin --> and <!-- <tag>:end --> in a Markdown file, or None."""
    import re
    if not path.exists():
        return None
    m = re.search(rf"<!-- {tag}:begin -->\s*```json\s*(.*?)```\s*<!-- {tag}:end -->", path.read_text(encoding="utf-8"), re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def brief_path(project: Path, flow: str | None = None) -> Path:
    """task_brief_<flow>.md when it exists (several flows in one project), else task_brief.md."""
    if flow:
        p = project / f"task_brief_{flow}.md"
        if p.exists():
            return p
    return project / BRIEF_REL


def read_brief(project: Path, flow: str | None = None) -> dict | None:
    return read_block(brief_path(project, flow), "vds-brief")


def get_flow(data: dict, flow_id: str) -> dict:
    flow = data["flows"].get(flow_id)
    if flow is None:
        raise StateError(f"unknown flow: {flow_id}")
    return flow


def stage_entered_at(flow: dict) -> str | None:
    for h in reversed(flow.get("history", [])):
        if h.get("stage") == flow["stage"]:
            return h.get("entered_at")
    return None


def next_stage(flow: dict) -> str:
    order = STAGES[flow["entry"]]
    skips = route_skips(flow)
    i = order.index(flow["stage"])
    for s in order[i + 1:]:
        if s not in skips:
            return s
    return "done"


def is_review_stage(flow: dict, stage: str | None = None) -> bool:
    return (stage or flow["stage"]) in REVIEW_STAGES[flow["entry"]]


def valid_confirmation(project: Path, flow: dict, conf: dict, prompts: dict | None = None) -> str | None:
    """Return None when `conf` is a valid confirmation for the flow's current stage, else the reason."""
    prompts = load_prompts(project) if prompts is None else prompts
    pid = conf.get("prompt_id")
    rec = prompts.get(pid or "")
    if rec is None:
        return f"prompt_id {pid!r} is not in {PROMPTS_REL}"
    if rec.get("source", "user") != "user":
        return f"prompt_id {pid!r} was not typed by the user (source={rec.get('source')})"
    entered = stage_entered_at(flow)
    if entered and rec.get("ts", "") <= entered:
        return f"prompt_id {pid!r} was recorded before stage {flow['stage']} began ({rec.get('ts')} <= {entered})"
    return None


# ---------------------------------------------------------------- commands

def cmd_new_flow(project: Path, a) -> dict:
    data = load_state(project)
    if a.entry not in STAGES:
        raise StateError(f"entry must be A or B, got {a.entry!r}")
    if a.parent and a.parent not in data["flows"]:
        raise StateError(f"unknown parent flow: {a.parent}")
    if a.parent and data["flows"][a.parent]["entry"] != "B":
        raise StateError("only an entry B flow can be a parent")
    if a.parent and a.entry != "A":
        raise StateError("a flow with a parent must be entry A")
    flow_id = a.flow
    if not flow_id:
        n = 1
        while f"{a.entry.lower()}{n}" in data["flows"]:
            n += 1
        flow_id = f"{a.entry.lower()}{n}"
    if flow_id in data["flows"]:
        raise StateError(f"flow already exists: {flow_id}")
    if not flow_id.replace("-", "").replace("_", "").isalnum():
        raise StateError("flow id must be letters, digits, '-' or '_'")
    first = STAGES[a.entry][0]
    data["flows"][flow_id] = {
        "entry": a.entry,
        "parent": a.parent,
        "stage": first,
        "route": None,
        "artifacts": {},
        "confirmations": [],
        "decisions": [],
        "history": [{"stage": first, "entered_at": now_iso()}],
    }
    save_state(project, data)
    return {"flow": flow_id, "entry": a.entry, "parent": a.parent, "stage": first}


def cmd_show(project: Path, a) -> dict:
    data = load_state(project)
    if a.flow:
        flow = get_flow(data, a.flow)
        return {"flow": a.flow, **flow, "review_stage": is_review_stage(flow) if flow["stage"] != "done" else False}
    return {
        "flows": {
            fid: {"entry": f["entry"], "parent": f["parent"], "stage": f["stage"], "route": f.get("route")}
            for fid, f in data["flows"].items()
        }
    }


def cmd_add_artifact(project: Path, a) -> dict:
    data = load_state(project)
    flow = get_flow(data, a.flow)
    stage = a.stage or flow["stage"]
    if stage not in STAGES[flow["entry"]]:
        raise StateError(f"stage {stage!r} does not exist for entry {flow['entry']}")
    p = Path(a.path)
    rel = (p if p.is_absolute() else (Path.cwd() / p)).resolve()
    try:
        rel = rel.relative_to(project)
    except ValueError:
        raise StateError(f"artifact must be inside the project: {a.path}")
    if not (project / rel).exists():
        raise StateError(f"artifact does not exist: {rel}")
    lst = flow["artifacts"].setdefault(stage, [])
    if str(rel) not in lst:
        lst.append(str(rel))
    save_state(project, data)
    return {"flow": a.flow, "stage": stage, "artifacts": lst}


def cmd_confirm(project: Path, a) -> dict:
    data = load_state(project)
    flow = get_flow(data, a.flow)
    if not is_review_stage(flow):
        raise StateError(f"stage {flow['stage']} is not a review point; no confirmation is needed")
    conf = {"stage": flow["stage"], "prompt_id": a.prompt_id, "decision": a.decision}
    reason = valid_confirmation(project, flow, conf)
    if reason:
        raise StateError(f"confirmation rejected: {reason}")
    flow["confirmations"].append(conf)
    save_state(project, data)
    return {"flow": a.flow, "confirmed": conf}


def cmd_note(project: Path, a) -> dict:
    data = load_state(project)
    flow = get_flow(data, a.flow)
    rec = {"date": now_iso(), "text": a.text}
    flow["decisions"].append(rec)
    save_state(project, data)
    return {"flow": a.flow, "decision": rec}


def cmd_set_route(project: Path, a) -> dict:
    data = load_state(project)
    flow = get_flow(data, a.flow)
    if flow["entry"] != "A" or flow["stage"] != "3":
        raise StateError("route can only be set in stage 3 of an entry A flow")
    if a.route not in ROUTES:
        raise StateError(f"route must be one of {', '.join(ROUTES)}")
    flow["route"] = a.route
    save_state(project, data)
    return {"flow": a.flow, "route": a.route}


def cmd_advance(project: Path, a) -> dict:
    import check_stage  # local import: check_stage imports this module

    data = load_state(project)
    flow = get_flow(data, a.flow)
    if flow["stage"] == "done":
        raise StateError(f"flow {a.flow} is already done")
    result = check_stage.check(project, a.flow, data=data)
    if not result["passed"]:
        return {"flow": a.flow, "advanced": False, "stage": flow["stage"], "failures": result["failures"]}
    frm = flow["stage"]
    to = next_stage(flow)
    flow["stage"] = to
    flow["history"].append({"stage": to, "entered_at": now_iso()})
    save_state(project, data)
    return {"flow": a.flow, "advanced": True, "from": frm, "to": to}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Read and update logs/workflow_state.json. The only supported writer.")
    p.add_argument("--project", help="project root (default: nearest ancestor of the cwd with logs/workflow_state.json)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("new-flow", help="start a flow at its first stage")
    s.add_argument("--entry", required=True, choices=sorted(STAGES))
    s.add_argument("--flow", help="flow id (default: a1, a2, ... or b1, b2, ...)")
    s.add_argument("--parent", help="entry B flow this hypothesis came from")

    s = sub.add_parser("show", help="print all flows, or one flow in full")
    s.add_argument("--flow")

    s = sub.add_parser("add-artifact", help="register an output file for a stage")
    s.add_argument("--flow", required=True)
    s.add_argument("--path", required=True)
    s.add_argument("--stage", help="default: the flow's current stage")

    s = sub.add_parser("confirm", help="record the user's decision at a review point")
    s.add_argument("--flow", required=True)
    s.add_argument("--prompt-id", required=True, help="prompt_id of the user message that holds the decision")
    s.add_argument("--decision", required=True, help="the user's decision in one line")

    s = sub.add_parser("note", help="append a decision to the flow's log")
    s.add_argument("--flow", required=True)
    s.add_argument("--text", required=True)

    s = sub.add_parser("set-route", help="set the route in stage 3")
    s.add_argument("--flow", required=True)
    s.add_argument("--route", required=True, choices=ROUTES)

    s = sub.add_parser("advance", help="run check_stage.py and move to the next stage only if it passes")
    s.add_argument("--flow", required=True)
    return p


COMMANDS = {
    "new-flow": cmd_new_flow,
    "show": cmd_show,
    "add-artifact": cmd_add_artifact,
    "confirm": cmd_confirm,
    "note": cmd_note,
    "set-route": cmd_set_route,
    "advance": cmd_advance,
}


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    project = Path(a.project).resolve() if a.project else find_project()
    try:
        if project is None or not (project / STATE_REL).is_file():
            raise StateError(f"no {STATE_REL} found; run the init skill first")
        out = COMMANDS[a.cmd](project, a)
    except StateError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    if a.cmd == "advance" and not out["advanced"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
