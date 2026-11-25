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
