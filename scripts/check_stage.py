#!/usr/bin/env python3
"""Check the exit conditions of a flow's current stage.

Rules live in a registry keyed by stage id. Every stage runs the common rules
(registered artifacts exist; review stages hold a valid user confirmation) plus
the rules registered for it. A stage with no registered rules fails, so a stage
cannot be passed before its checks exist.

Standard library only. Prints one JSON object; exit 0 when the stage passes,
1 when it fails, 2 on usage or state errors.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import state  # noqa: E402


@dataclass
class Ctx:
    project: Path
    flow_id: str
    flow: dict
    data: dict

    @property
    def stage(self) -> str:
        return self.flow["stage"]

    def artifacts(self, stage: str | None = None) -> list[str]:
        return self.flow.get("artifacts", {}).get(stage or self.stage, [])

    def path(self, rel: str) -> Path:
        return self.project / rel


Rule = Callable[[Ctx], list[str]]

COMMON_RULES: list[Rule] = []
RULES: dict[str, list[Rule]] = {}


def common(fn: Rule) -> Rule:
    COMMON_RULES.append(fn)
    return fn


def rule(*stages: str):
    """Register `fn` as an exit rule for each stage in `stages`."""
    def deco(fn: Rule) -> Rule:
        for s in stages:
            RULES.setdefault(s, []).append(fn)
        return fn
    return deco


@common
def artifacts_exist(ctx: Ctx) -> list[str]:
    return [f"registered artifact is missing: {p}" for p in ctx.artifacts() if not ctx.path(p).exists()]


@common
def review_confirmed(ctx: Ctx) -> list[str]:
    if not state.is_review_stage(ctx.flow):
        return []
    prompts = state.load_prompts(ctx.project)
    reasons = []
    for conf in ctx.flow.get("confirmations", []):
        if conf.get("stage") != ctx.stage:
            continue
        reason = state.valid_confirmation(ctx.project, ctx.flow, conf, prompts)
        if reason is None:
            return []
        reasons.append(reason)
    msg = f"stage {ctx.stage} is a review point and has no valid user confirmation"
    return [msg] + reasons


# ---------------------------------------------------------------- stage 1: acquire

SOURCE_KEYS = ("source_type", "location", "retrieved_at", "rows", "sha256", "file")
SQL_SOURCES = {"sqlite", "postgres", "mysql", "bigquery", "snowflake", "redshift"}


def _sha256(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def snapshots(ctx: Ctx, stage: str = "1") -> list[str]:
    return [a for a in ctx.artifacts(stage) if a.startswith("data/raw/") and a.endswith(".parquet")]


@rule("1")
def snapshot_with_source_record(ctx: Ctx) -> list[str]:
    """Stage 1 exit: a snapshot exists with its source record (SPEC 5), unchanged and read-only."""
    import json
    import stat as st
    snaps = snapshots(ctx)
    if not snaps:
        return ["stage 1 needs at least one data/raw/<name>.parquet snapshot registered with state.py add-artifact"]
    out = []
    for a in snaps:
        p = ctx.path(a)
        rec_p = p.with_name(p.stem + ".source.json")
        if not rec_p.exists():
            out.append(f"{a}: source record {rec_p.name} is missing; make snapshots with snapshot.py")
            continue
        try:
            rec = json.loads(rec_p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            out.append(f"{rec_p.name} is not valid JSON")
            continue
        missing = [k for k in SOURCE_KEYS if rec.get(k) in (None, "")]
        if rec.get("source_type") in SQL_SOURCES and not rec.get("query"):
            missing.append("query")
        if missing:
            out.append(f"{rec_p.name} lacks {', '.join(missing)}")
        if p.exists() and rec.get("sha256") and _sha256(p) != rec["sha256"]:
            out.append(f"{a} changed after the snapshot was taken (sha256 differs from {rec_p.name}); raw snapshots are never modified")
        for f in (p, rec_p):
            if f.exists() and f.stat().st_mode & (st.S_IWUSR | st.S_IWGRP | st.S_IWOTH):
                out.append(f"{f.relative_to(ctx.project)} is writable; raw snapshots must be read-only")
    return out


# ---------------------------------------------------------------- stage 2: understand

TODO_MARK = "（待填）"


@rule("2")
def profile_report_complete(ctx: Ctx) -> list[str]:
    """Stage 2 exit: a profile report and suspicion list for every snapshot, fully filled in (SPEC 5)."""
    import json
    reports = [a for a in ctx.artifacts("2") if a.startswith("reports/profile_") and a.endswith(".md")]
    if not reports:
        return ["stage 2 needs reports/profile_<name>.md registered with state.py add-artifact"]
    out, profiled = [], set()
    for a in reports:
        md_p = ctx.path(a)
        js_p = md_p.with_suffix(".json")
        if not js_p.exists():
            out.append(f"{a}: {js_p.name} is missing; draft the report with profile.py")
            continue
        text = md_p.read_text(encoding="utf-8")
        prof = json.loads(js_p.read_text(encoding="utf-8"))
        profiled.add(Path(prof.get("input", "")).name)
        if TODO_MARK in text:
            out.append(f"{a} still has {text.count(TODO_MARK)} {TODO_MARK} sections; fill what a row is and what each column means")
        if "## 疑點清單" not in text:
            out.append(f"{a} has no 疑點清單 section")
        sus_part = text.split("## 疑點清單", 1)[-1]
        dropped = [x["id"] for x in prof.get("suspicions", []) if f"| {x['id']} |" not in sus_part]
        if dropped:
            out.append(f"{a} dropped suspicions found by profile.py: {', '.join(dropped)}; keep every one and say how it is handled")
    for snap in snapshots(ctx, "1"):
        if Path(snap).name not in profiled:
            out.append(f"snapshot {snap} has no profile report")
    return out


def check(project: Path, flow_id: str, data: dict | None = None) -> dict:
    data = state.load_state(project) if data is None else data
    flow = state.get_flow(data, flow_id)
    ctx = Ctx(project=project, flow_id=flow_id, flow=flow, data=data)
    failures: list[str] = []
    stage_rules = RULES.get(ctx.stage, [])
    if not stage_rules:
        failures.append(f"no exit rules are registered for stage {ctx.stage}; it cannot pass yet")
    for fn in COMMON_RULES + stage_rules:
        try:
            failures += fn(ctx)
        except Exception as e:  # a rule that cannot run counts as failed
            failures.append(f"rule {fn.__name__} could not run: {type(e).__name__}: {e}")
    return {"flow": flow_id, "stage": ctx.stage, "passed": not failures, "failures": failures}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check the exit conditions of a flow's current stage.")
    p.add_argument("--project", help="project root (default: nearest ancestor of the cwd with logs/workflow_state.json)")
    p.add_argument("--flow")
    p.add_argument("--list-rules", action="store_true", help="print the registered rules per stage and exit")
    a = p.parse_args(argv)
    if a.list_rules:
        print(json.dumps({
            "common": [f.__name__ for f in COMMON_RULES],
            "stages": {s: [f.__name__ for f in fns] for s, fns in RULES.items()},
        }))
        return 0
    if not a.flow:
        p.error("--flow is required")
    project = Path(a.project).resolve() if a.project else state.find_project()
    try:
        if project is None:
            raise state.StateError(f"no {state.STATE_REL} found")
        out = check(project, a.flow)
    except state.StateError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
