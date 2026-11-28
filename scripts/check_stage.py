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
import run as executor  # noqa: E402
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


def snapshots(ctx: Ctx, stage: str | None = None) -> list[str]:
    stage = stage or ("B2" if ctx.flow.get("entry") == "B" else "1")
    return [a for a in ctx.artifacts(stage) if a.startswith("data/raw/") and a.endswith(".parquet")]


@rule("1", "B2")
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

TODO_MARK = "[TO FILL]"


@rule("2", "B2")
def profile_report_complete(ctx: Ctx) -> list[str]:
    """Stage 2 exit (and part of B2): a profile report and suspicion list for every snapshot, fully filled in (SPEC 5)."""
    import json
    st = "B2" if ctx.flow.get("entry") == "B" else "2"
    reports = [a for a in ctx.artifacts(st) if a.startswith("reports/profile_") and a.endswith(".md") and not a.endswith("_media.md")]
    if not reports:
        return [f"stage {st} needs reports/profile_<name>.md registered with state.py add-artifact"]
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
        if "## Suspicions" not in text:
            out.append(f"{a} has no Suspicions section")
        sus_part = text.split("## Suspicions", 1)[-1]
        dropped = [x["id"] for x in prof.get("suspicions", []) if f"| {x['id']} |" not in sus_part]
        if dropped:
            out.append(f"{a} dropped suspicions found by profile.py: {', '.join(dropped)}; keep every one and say how it is handled")
    for snap in snapshots(ctx):
        if Path(snap).name not in profiled:
            out.append(f"snapshot {snap} has no profile report")
    return out


# ---------------------------------------------------------------- shared helpers

import json as _json

TASK_TYPES = {"binary", "multiclass", "regression", "analysis", "forecast"}
METRICS = {"roc_auc", "f1_macro", "accuracy", "recall", "precision", "rmse", "mae", "r2"}
ROUTE_FOR_TASK = {"analysis": {"analysis"}, "forecast": {"timeseries"},
                  "binary": {"tabular", "image", "text"}, "multiclass": {"tabular", "image", "text"}, "regression": {"tabular", "image", "text"}}
VERDICT_PASS = "Verdict: pass"


def flow_report(ctx: Ctx, name: str) -> Path:
    return ctx.project / "reports" / ctx.flow_id / name


def unfilled(p: Path, label: str) -> list[str]:
    if not p.exists():
        return [f"{label} is missing"]
    text = p.read_text(encoding="utf-8")
    n = text.count(TODO_MARK)
    return [f"{label} still has {n} {TODO_MARK} sections"] if n else []


def holdout_references(project: Path) -> list[str]:
    hits = []
    for d in ("src", "notebooks"):
        for p in (project / d).rglob("*"):
            if p.is_file() and p.suffix in (".py", ".ipynb", ".r", ".sql", ".sh") and "holdout" in p.read_text(encoding="utf-8", errors="replace").lower():
                hits.append(str(p.relative_to(project)))
    return [f"{h} mentions 'holdout'; nothing before stage 7 and no delivered file may reference the test set" for h in hits]


def read_json(p: Path) -> dict:
    try:
        return _json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def src_hashes(project: Path) -> dict:
    import hashlib
    return {str(p.relative_to(project)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((project / "src").rglob("*.py"))}


def smoke_current(ctx: Ctx) -> list[str]:
    """The flow's latest smoke test run through the executor passed on the current src/ (DECISIONS 142)."""
    rec = executor.smoke(ctx.project, ctx.flow_id)
    if not rec.get("ok"):
        return ["the latest smoke test run is missing or failed; run smoke_test.py through scripts/run.py"]
    if rec.get("src_hashes") != src_hashes(ctx.project):
        return ["src/ changed after the last passing smoke test; rerun smoke_test.py through scripts/run.py"]
    return []


def newer_than(p: Path, others: list[Path]) -> bool:
    t = p.stat().st_mtime
    return all(t >= o.stat().st_mtime for o in others if o.exists())


def verdict(p: Path) -> str | None:
    if not p.exists():
        return None
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("Verdict:"):
            return line.strip()
    return None


# ---------------------------------------------------------------- stage 0: problem

@rule("0")
def brief_complete(ctx: Ctx) -> list[str]:
    """Stage 0 exit: task_brief.md has goal, metric, success criterion and constraints (SPEC 5)."""
    p = state.brief_path(ctx.project, ctx.flow_id)
    rel = str(p.relative_to(ctx.project))
    if rel not in ctx.artifacts("0"):
        return [f"register {rel} with state.py add-artifact in stage 0 (task_brief_{ctx.flow_id}.md when the project has several flows)"]
    out = unfilled(p, rel)
    b = state.read_brief(ctx.project, ctx.flow_id)
    if b is None:
        return out + ["task_brief.md has no valid machine-readable block (<!-- vds-brief:begin --> ... <!-- vds-brief:end -->)"]
    tt = b.get("task_type")
    if tt not in TASK_TYPES:
        out.append(f"task_type must be one of {sorted(TASK_TYPES)}")
    if not b.get("goal") or TODO_MARK in str(b.get("goal")) or "TO FILL" in str(b.get("goal")):
        out.append("goal is empty")
    if not isinstance(b.get("constraints"), list) or not b["constraints"] or any("TO FILL" in str(c) for c in b["constraints"]):
        out.append("constraints must be a non-empty list (write [\"none\"] when there are none)")
    mr = b.get("max_rounds")
    if not isinstance(mr, int) or mr < 1:
        out.append("max_rounds must be a positive integer (default 10)")
    if tt != "analysis":
        if b.get("metric") not in METRICS:
            out.append(f"metric must be one of {sorted(METRICS)}")
        if b.get("direction") not in ("max", "min"):
            out.append("direction must be max or min")
        try:
            float(b.get("success_threshold"))
        except (TypeError, ValueError):
            out.append("success_threshold must be a number")
        if not b.get("target") or "TO FILL" in str(b.get("target")):
            out.append("target is empty")
    elif ctx.flow.get("parent"):
        # DECISIONS 134: an analysis flow from entry B recomputes one named estimate on the confirmation set.
        if not b.get("target") or "TO FILL" in str(b.get("target")):
            out.append("target is empty (an analysis flow from an exploration splits on it)")
        if not b.get("estimate") or "TO FILL" in str(b.get("estimate")):
            out.append("estimate is empty: name the estimate src/analyze.py reports and the confirmation set must confirm")
        if b.get("direction") not in ("max", "min"):
            out.append("direction must be max or min")
        try:
            float(b.get("success_threshold"))
        except (TypeError, ValueError):
            out.append("success_threshold must be a number")
    return out


# ---------------------------------------------------------------- stage 3: route

@rule("3")
def route_chosen(ctx: Ctx) -> list[str]:
    """Stage 3 exit: the route is one of the five and fits the task type."""
    r = ctx.flow.get("route")
    if r not in state.ROUTES:
        return [f"set the route with state.py set-route (one of {', '.join(state.ROUTES)})"]
    tt = (state.read_brief(ctx.project, ctx.flow_id) or {}).get("task_type")
    if tt in ROUTE_FOR_TASK and r not in ROUTE_FOR_TASK[tt]:
        return [f"route {r} does not fit task_type {tt} (allowed: {sorted(ROUTE_FOR_TASK[tt])})"]
    return []


# ---------------------------------------------------------------- stage 4: validation design

@rule("4")
def holdout_sealed(ctx: Ctx) -> list[str]:
    """Stage 4 exit: split.py sealed a test set and wrote the split record (SPEC 5)."""
    rec_p = ctx.project / "experiments" / ctx.flow_id / "split.json"
    rec = read_json(rec_p)
    if not rec:
        return [f"experiments/{ctx.flow_id}/split.json is missing; split with split.py or split_time.py"]
    out = []
    test = ctx.project / "data/holdout" / ctx.flow_id / "test.parquet"
    try:
        if not test.is_file() or test.stat().st_size == 0:
            out.append(f"sealed test set data/holdout/{ctx.flow_id}/test.parquet is missing")
    except PermissionError:
        out.append("cannot see data/holdout (permission denied)")
    train = ctx.project / rec.get("train_file", "")
    if not train.is_file() or _sha256(train) != rec.get("train_sha256"):
        out.append("the development set is missing or changed after the split")
    if rec.get("group") and rec.get("group_values_in_both"):
        out.append(f"{rec['group_values_in_both']} values of {rec['group']} are in both sets")
    if rec.get("method") == "time" and not rec.get("time_ordered", False):
        out.append("time split record does not confirm test rows are later than development rows")
    if ctx.flow.get("parent") and rec.get("method") != "parent_confirmation_set":
        out.append("this flow came from an exploration; its test set must be the parent's confirmation set (split.py --from-parent)")
    brief = state.read_brief(ctx.project, ctx.flow_id) or {}
    if (brief.get("task_type") == "forecast" or ctx.flow.get("route") == "timeseries") and rec.get("method") != "time":
        out.append("a forecast needs a time-ordered split (split_time.py); a random split lets the model see the future")
    if brief.get("group_column") and rec.get("method") not in ("group", "parent_confirmation_set") and brief.get("task_type") != "forecast":
        out.append(f"task_brief.md names group_column {brief['group_column']!r}; split with split.py --method group so no group spans both sets")
    return out


# ---------------------------------------------------------------- stage 5: cleaning and features

@rule("5")
def pipeline_reviewed(ctx: Ctx) -> list[str]:
    """Stage 5 exit: a rerunnable pipeline in src/, feature list, and a passed leakage review (SPEC 5)."""
    out = []
    if not (ctx.project / "src/pipeline.py").exists():
        out.append("src/pipeline.py is missing")
    out += holdout_references(ctx.project)
    out += smoke_current(ctx)
    log = flow_report(ctx, "cleaning_log.md")
    if not log.exists() or not log.read_text(encoding="utf-8").strip():
        out.append(f"reports/{ctx.flow_id}/cleaning_log.md is missing or empty")
    if ctx.flow.get("route") == "analysis":
        out += unfilled(flow_report(ctx, "analysis.md"), f"reports/{ctx.flow_id}/analysis.md")
        if not any(r.get("file", "").startswith("src/") for r in executor.successful(ctx.project, ctx.flow_id)):
            out.append("no successful executor run of a src/ file in this flow; the numbers in analysis.md must come from "
                       "code run through scripts/run.py (DECISIONS 142)")
        if state.confirms_on_parent(ctx.flow) and not (ctx.project / "src/analyze.py").exists():
            out.append("src/analyze.py is missing; evaluate_holdout.py runs it on the confirmation set (DECISIONS 134)")
        return out
    fl = flow_report(ctx, "feature_list.md")
    out += unfilled(fl, f"reports/{ctx.flow_id}/feature_list.md")
    lr = flow_report(ctx, "leakage_review.md")
    v = verdict(lr)
    if v is None:
        out.append(f"reports/{ctx.flow_id}/leakage_review.md has no verdict; ask the leakage-reviewer agent")
    elif v != VERDICT_PASS:
        out.append(f"leakage review did not pass ({v}); fix the pipeline and review again")
    elif not newer_than(lr, [fl, *sorted((ctx.project / "src").rglob("*.py"))]):
        out.append("src/ or the feature list changed after the leakage review; review again")
    return out


# ---------------------------------------------------------------- stage 6: modeling loop

@rule("6")
def modeling_stopped(ctx: Ctx) -> list[str]:
    """Stage 6 exit: baseline first, rounds within the limit, a stop condition, a best checkpoint (SPEC 5)."""
    out = []
    rounds = executor.rounds(ctx.project, ctx.flow_id)
    if not rounds:
        return ["no successful trainer run of this flow; train with train.py through scripts/run.py"]
    if not rounds[0].get("baseline"):
        out.append("round 1 is not a baseline model")
    mr = (state.read_brief(ctx.project, ctx.flow_id) or {}).get("max_rounds", 10)
    if len(rounds) > mr:
        out.append(f"{len(rounds)} rounds exceed max_rounds {mr}")
    st = executor.status(ctx.project, ctx.flow_id)
    if st.get("stop") not in ("success", "no_improvement", "max_rounds"):
        out.append("no stop condition holds yet (success, two rounds without improvement, or max_rounds)")
    if not st.get("best_checkpoint") or not (ctx.project / st["best_checkpoint"]).exists():
        out.append("the best round has no checkpoint")
    elif executor.produced_by(ctx.project, st["best_checkpoint"]) is None:
        out.append(f"{st['best_checkpoint']} is not the file a successful executor run wrote; retrain the round through scripts/run.py")
    if not (ctx.project / "src/predict.py").exists():
        out.append("src/predict.py is missing; evaluate_holdout.py runs it")
    route = ctx.flow.get("route")
    models = {r.get("model") for r in rounds}
    if route == "timeseries" and not {"naive", "seasonal_naive"} <= models:
        out.append("forecasting needs both naive and seasonal_naive backtest rounds to compare against (SPEC 8)")
    if route in ("image", "text") and not any(r.get("pretrained") for r in rounds):
        out.append(f"the {route} route fine-tunes a pretrained model; no round records one (finetune_torch.py or finetune_tf.py)")
    out += smoke_current(ctx)
    out += holdout_references(ctx.project)
    return out


# ---------------------------------------------------------------- stage 7: evaluation

@rule("7")
def evaluated_once_and_reviewed(ctx: Ctx) -> list[str]:
    """Stage 7 exit: the test set used exactly once via evaluate_holdout.py; report reviewed (SPEC 5)."""
    out = []
    ap = ctx.project / state.ACCESS_REL
    recs = [_json.loads(l) for l in ap.read_text().splitlines() if l.strip()] if ap.exists() else []
    mine = [r for r in recs if r.get("flow") == ctx.flow_id]
    rep = flow_report(ctx, "eval_report.md")
    out += unfilled(rep, f"reports/{ctx.flow_id}/eval_report.md")
    if ctx.flow.get("route") == "analysis" and not state.confirms_on_parent(ctx.flow):
        if mine:
            out.append("the analysis route must not touch a test set")
    else:
        done = [r for r in mine if r.get("status") in ("ok", "failed")]
        if len(done) != 1 or len([r for r in mine if r.get("status") == "started"]) != 1:
            out.append(f"expected exactly one evaluate_holdout.py run for {ctx.flow_id}, found {len(done)}")
        elif done[0].get("status") != "ok":
            out.append("the only evaluation failed; stop and let the user decide (obtain new data, or re-split and mark the test set as contaminated in the report)")
        elif rep.exists():
            v = done[0].get("value")
            text = rep.read_text(encoding="utf-8")
            if v is not None and not any(f"{v:.{k}f}" in text for k in (2, 3, 4)):
                out.append(f"eval_report.md does not state the test set value {v:.4f} from evaluate_holdout.py")
    rv = flow_report(ctx, "eval_review.md")
    v = verdict(rv)
    if v is None:
        out.append(f"reports/{ctx.flow_id}/eval_review.md has no verdict; ask the eval-reviewer agent")
    elif v != VERDICT_PASS:
        out.append(f"evaluation review did not pass ({v})")
    elif rep.exists() and not newer_than(rv, [rep]):
        out.append("eval_report.md changed after the review; review again")
    return out


# ---------------------------------------------------------------- stage 8: delivery

@rule("8")
def delivered(ctx: Ctx) -> list[str]:
    """Stage 8 exit: the notebook ran from a fresh kernel as delivered; one-page summary (SPEC 5)."""
    out = []
    nbs = [a for a in ctx.artifacts("8") if a.endswith(".ipynb")]
    if not nbs:
        out.append("register the delivered notebook (.ipynb) in stage 8")
    for nb in nbs:
        p = ctx.path(nb)
        src = p.with_suffix(".py") if p.with_suffix(".py").exists() else p
        fid = executor.file_id(ctx.project, src)
        runs = [r for r in executor.records(ctx.project) if r.get("file") == fid]
        if not runs:
            out.append(f"{fid} never ran through the executor; run it with scripts/run.py --flow {ctx.flow_id} {fid}")
            continue
        last = runs[-1]
        rel = str(p.relative_to(ctx.project)) if p.is_relative_to(ctx.project) else nb
        if last.get("exit_code") != 0 or (executor.read_output(ctx.project, last, "notebook.json") or {}).get("ok") is not True:
            out.append(f"the latest executor run of {fid} ({last.get('run_id')}) failed; fix the notebook and run it again")
        elif last.get("file_sha256") != _sha256(src):
            out.append(f"{fid} changed after its last run; run it again with scripts/run.py")
        elif not executor.output_ok(ctx.project, last, rel):
            out.append(f"{nb} is not the notebook that run {last.get('run_id')} wrote; run it again with scripts/run.py")
    out += unfilled(flow_report(ctx, "summary.md"), f"reports/{ctx.flow_id}/summary.md")
    out += holdout_references(ctx.project)
    return out


# ---------------------------------------------------------------- entry B: exploration

@rule("B1")
def scope_defined(ctx: Ctx) -> list[str]:
    """B1 exit: scope_brief.md complete with an outcome column; known_facts.md in the project (SPEC 6)."""
    p = ctx.project / f"scope_brief_{ctx.flow_id}.md"
    p = p if p.exists() else ctx.project / "scope_brief.md"
    out = []
    if str(p.relative_to(ctx.project)) not in ctx.artifacts("B1"):
        out.append(f"register {p.name} with state.py add-artifact in B1")
    out += unfilled(p, p.name)
    sc = state.read_block(p, "vds-scope")
    if not sc or not sc.get("outcome") or "TO FILL" in str(sc.get("outcome")):
        out.append(f"{p.name} has no machine-readable outcome (<!-- vds-scope:begin --> ... <!-- vds-scope:end -->)")
    if not (ctx.project / "known_facts.md").exists():
        out.append("known_facts.md is missing in the project root; copy it from the data-exploration skill's reference/")
    return out


@rule("B2")
def findings_replicated_and_reviewed(ctx: Ctx) -> list[str]:
    """B2 exit: confirmation set sealed, every listed finding replicated, findings reviewed (SPEC 6)."""
    import re
    out = []
    rec = read_json(ctx.project / "experiments" / ctx.flow_id / "exploration_split.json")
    if not rec:
        return ["experiments/<flow>/exploration_split.json is missing; run scan.py split before scanning"]
    conf = ctx.project / rec.get("confirm_file", "")
    try:
        if not conf.is_file():
            out.append("the sealed confirmation set is missing")
    except PermissionError:
        out.append("cannot see data/holdout (permission denied)")
    fj = read_json(ctx.project / "reports" / ctx.flow_id / "findings.json")
    if not fj:
        return out + ["reports/<flow>/findings.json is missing; run scan.py scan and replicate.py"]
    md = ctx.project / "reports" / ctx.flow_id / "findings.md"
    out += unfilled(md, f"reports/{ctx.flow_id}/findings.md")
    if md.exists():
        listed = set(re.findall(r"^\|\s*(F\d{2})\s*\|", md.read_text(encoding="utf-8"), re.MULTILINE))
        kept = {f["id"] for f in fj.get("replicated", [])}
        extra = sorted(listed - kept)
        if extra:
            out.append(f"findings.md lists {extra}, which did not replicate; only replicated findings may be listed")
    rv = ctx.project / "reports" / ctx.flow_id / "finding_review.md"
    v = verdict(rv)
    if v is None:
        out.append(f"reports/{ctx.flow_id}/finding_review.md has no verdict; ask the finding-reviewer agent")
    elif v != VERDICT_PASS:
        out.append(f"finding review did not pass ({v})")
    elif md.exists() and not newer_than(rv, [md]):
        out.append("findings.md changed after the review; review again")
    acc = ctx.project / state.ACCESS_REL
    if acc.exists() and any(_json.loads(l).get("flow") == ctx.flow_id for l in acc.read_text().splitlines() if l.strip()):
        out.append("the confirmation set of this exploration was evaluated; entry B never reads it")
    return out


@rule("B3")
def picks_recorded(ctx: Ctx) -> list[str]:
    """B3 exit: the user's picks became entry A flows, and the reasons were added to known_facts.md (SPEC 6)."""
    import datetime as dt
    out = []
    kids = [f for f in ctx.data["flows"].values() if f.get("parent") == ctx.flow_id]
    none_picked = any(str(d.get("text", "")).startswith("None picked") for d in ctx.flow.get("decisions", []))
    if not kids and not none_picked:
        out.append("no entry A flow has this flow as parent; create one per picked finding (state.py new-flow --entry A --parent ...), "
                   "or record `state.py note --text \"None picked: <reason>\"`")
    kf = ctx.project / "known_facts.md"
    entered = state.stage_entered_at(ctx.flow)
    if not kf.exists():
        out.append("known_facts.md is missing")
    elif entered:
        t = dt.datetime.fromtimestamp(kf.stat().st_mtime, dt.timezone.utc).isoformat()
        if t <= entered:
            out.append("known_facts.md was not updated in B3; add the reasons for each pick and rejection")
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
