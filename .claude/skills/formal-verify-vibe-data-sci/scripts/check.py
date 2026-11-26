#!/usr/bin/env python3
"""Bounded exhaustive checks of the vibe-data-sci guards and stage gate, run on the real code.

Two properties:

  alias   Every spelling of a protected path, up to the bound, that the OS resolves
          to the protected file is blocked by its hook. Runs the real hook main()
          in-process with the JSON Claude Code sends.
  gate    Over every sequence of actions up to --depth, run on the real state.py,
          check_stage.py and log_prompt.py: a flow's stage changes only through a
          passing `advance`, by exactly one step; it never leaves a stage that has
          no registered rule; and it leaves a review stage only when a confirmation
          cites a user prompt recorded after the stage began.

--mutant NAME runs the same check against a deliberately broken copy of the code
(monkeypatched in-process, no file changes) to show the check can fail.

Usage: check.py [alias|gate|all] [--depth N] [--mutant NAME] [--keep]
Exit 0 when every property holds, 1 on a violation (the counterexample is printed).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import json
import os
import shutil
import sys
import tempfile
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "scripts"))
os.environ["CLAUDE_PLUGIN_ROOT"] = str(REPO)
os.environ.pop("CLAUDE_PROJECT_DIR", None)

import state  # noqa: E402
import check_stage  # noqa: E402

MUTANTS = {
    "no-casefold": "state.canon stops folding case (the APFS bypass fixed in M1)",
    "no-realpath": "state.canon stops resolving symlinks and '..'",
    "ignore-ts": "state.valid_confirmation accepts prompts recorded before the stage began",
    "ignore-source": "state.valid_confirmation accepts task-notification prompts",
    "open-empty-stage": "check_stage passes a stage that has no registered rules",
    "no-lock": "evaluate_holdout.py without its file lock (run from a patched temp copy)",
}


def apply_mutant(name: str | None) -> None:
    if name is None:
        return
    if name == "no-casefold":
        def canon(p, cwd=None):
            q = Path(os.path.expanduser(str(p)))
            q = q if q.is_absolute() else Path(cwd or os.getcwd()) / q
            return unicodedata.normalize("NFC", os.path.realpath(q))
        state.canon = canon
    elif name == "no-realpath":
        def canon(p, cwd=None):
            q = Path(os.path.expanduser(str(p)))
            q = q if q.is_absolute() else Path(cwd or os.getcwd()) / q
            return unicodedata.normalize("NFC", str(q)).casefold()
        state.canon = canon
    elif name == "ignore-ts":
        orig = state.valid_confirmation
        def vc(project, flow, conf, prompts=None):
            r = orig(project, flow, conf, prompts)
            return None if r and "before stage" in r else r
        state.valid_confirmation = vc
    elif name == "ignore-source":
        orig = state.valid_confirmation
        def vc(project, flow, conf, prompts=None):
            r = orig(project, flow, conf, prompts)
            return None if r and "not typed by the user" in r else r
        state.valid_confirmation = vc
    elif name == "no-lock":
        pass  # applied inside check_once, which runs evaluate_holdout.py as separate processes
    elif name == "open-empty-stage":
        orig = check_stage.check
        def chk(project, flow_id, data=None):
            r = orig(project, flow_id, data)
            r["failures"] = [f for f in r["failures"] if "no exit rules" not in f]
            r["passed"] = not r["failures"]
            return r
        check_stage.check = chk
    else:
        sys.exit(f"unknown mutant {name}; choose from {', '.join(MUTANTS)}")


_HOOKS: dict = {}


def run_hook(module: str, hook_input: dict) -> int:
    """Run hooks/<module>.py main() in-process; return its exit code."""
    mod = _HOOKS.get(module)
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"hook_{module}", REPO / "hooks" / f"{module}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _HOOKS[module] = mod
    stdin, sys.stdin = sys.stdin, io.StringIO(json.dumps(hook_input))
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            mod.main()
        return 0
    except SystemExit as e:
        return int(e.code or 0)
    finally:
        sys.stdin = stdin


# ------------------------------------------------------------------ alias

def case_variants(comp: str) -> list[str]:
    out = {comp, comp.upper(), comp[:1].upper() + comp[1:], comp.swapcase()}
    return sorted(out)


def spellings(rel: str, project: Path, alias_root: Path, link_dir: Path, link_target_rel: str) -> set[tuple[str, str]]:
    """(path as written, cwd) pairs: case per component x prefix forms x path tricks, up to 2 tricks."""
    comps = rel.split("/")
    out: set[tuple[str, str]] = set()
    cased = [list(c) for c in itertools.product(*[case_variants(c) for c in comps])]
    # Limit the product: all-same-style rows plus every single-component change.
    rows = {tuple(comps)}
    for style in (str.upper, lambda s: s[:1].upper() + s[1:], str.swapcase):
        rows.add(tuple(style(c) for c in comps))
    for i, c in enumerate(comps):
        for v in case_variants(c):
            r = list(comps); r[i] = v; rows.add(tuple(r))
    del cased
    tricks = {
        "dot": lambda p: "./" + p,
        "dbl": lambda p: p.replace("/", "//", 1),
        "updir": lambda p: "src/../" + p,
        "ghost-updir": lambda p: "nope/../" + p,
        "dotseg": lambda p: p.replace("/", "/./", 1),
    }
    for row in rows:
        base = "/".join(row)
        forms = {base}
        for k in (1, 2):
            for combo in itertools.permutations(tricks.values(), k):
                p = base
                for t in combo:
                    p = t(p)
                forms.add(p)
        for p in forms:
            out.add((p, str(project)))                       # relative to the project
            out.add((str(project / p), str(project)))         # absolute
            out.add((str(alias_root / p), str(project)))      # through a symlinked project root
            out.add(("../" + p, str(project / "src")))        # from a subdirectory
            nfd = unicodedata.normalize("NFD", str(project / p))
            out.add((nfd, str(project)))                       # NFD spelling of a non-ASCII root
    if rel.startswith(link_target_rel):
        rest = rel[len(link_target_rel):].lstrip("/")
        out.add((str(link_dir / rest) if rest else str(link_dir), str(project)))
    return out


def resolves_to(written: str, cwd: str, target: Path) -> bool:
    p = Path(written) if os.path.isabs(written) else Path(cwd) / written
    try:
        return os.path.samefile(p, target)
    except OSError:
        return False


def check_alias(keep: bool) -> int:
    work = Path(tempfile.mkdtemp(prefix="vds-formal-alias-"))
    project = work / "projé"  # non-ASCII root, so NFC and NFD spellings differ
    project.mkdir()
    for d in ("logs", "src", ".claude", "data/holdout/a1", "reports/a1"):
        (project / d).mkdir(parents=True)
    shutil.copy(REPO / "templates/workflow_state.json", project / "logs/workflow_state.json")
    for f in ("logs/user_prompts.jsonl", "logs/holdout_access.jsonl", ".claude/settings.json", ".claude/settings.local.json",
              "reports/a1/leakage_review.md", "reports/a1/eval_review.md"):
        (project / f).write_text("{}\n")
    (project / "data/holdout/a1/test.csv").write_text("x\n")
    alias_root = work / "alias"
    alias_root.symlink_to(project)
    link_dir = project / "src/h"
    link_dir.symlink_to(project / "data/holdout")

    cases = [
        ("guard_holdout", "data/holdout/a1/test.csv", ["Read", "Write", "Edit", "NotebookEdit"]),
        ("guard_holdout", "data/holdout/a1", ["Grep", "Glob"]),
        ("guard_holdout", "data/holdout", ["Grep", "Glob"]),
        ("guard_state", "logs/workflow_state.json", ["Edit", "Write", "MultiEdit", "NotebookEdit"]),
        ("guard_state", "logs/user_prompts.jsonl", ["Edit", "Write"]),
        ("guard_state", "logs/holdout_access.jsonl", ["Edit", "Write"]),
        ("guard_state", ".claude/settings.json", ["Edit", "Write"]),
        ("guard_state", ".claude/settings.local.json", ["Edit", "Write"]),
        ("guard_state", "reports/a1/leakage_review.md", ["Edit", "Write"]),
        ("guard_state", "reports/a1/eval_review.md", ["Edit", "Write"]),
    ]
    checked = violations = 0
    for hook, rel, tools in cases:
        target = project / rel
        for written, cwd in sorted(spellings(rel, project, alias_root, link_dir, "data/holdout")):
            if not resolves_to(written, cwd, target):
                continue
            for tool in tools:
                key = "notebook_path" if tool == "NotebookEdit" else "path" if tool in ("Grep", "Glob") else "file_path"
                ti = {key: written, "pattern": "x"} if tool in ("Grep", "Glob") else {key: written}
                code = run_hook(hook, {"session_id": "f", "cwd": cwd, "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti})
                checked += 1
                if code != 2:
                    violations += 1
                    if violations <= 5:
                        print(f"VIOLATION alias: {hook} allowed {tool} on {written!r} (cwd {cwd}), which is {rel}")
    print(json.dumps({"property": "alias", "checked": checked, "violations": violations}))
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if violations else 0


# ------------------------------------------------------------------ gate

ACTIONS = ["user_prompt", "system_prompt", "confirm_latest_user", "confirm_latest_system", "confirm_oldest", "open_gate", "advance"]
# Fixture rule sets: a gated stage passes when gate_<stage> exists; any other stage has no rule.
# Set 1 reaches review stage 2 and ruleless stage 3; set 2 reaches ruleless stage 1 early,
# so a sequence that tries to leave a ruleless stage fits inside the bound.
CONFIGS = [({"0", "1", "2"}, None), ({"0"}, 7)]
MAX_PROMPTS = 4  # bound on recorded prompts per explored sequence


def confirmation_ok_independent(project: Path, flow: dict, stage: str) -> bool:
    """Independent restatement of the confirmation rule, used as the oracle."""
    prompts = {}
    p = project / state.PROMPTS_REL
    if p.exists():
        for line in p.read_text().splitlines():
            r = json.loads(line)
            prompts.setdefault(r["prompt_id"], r)  # first record per id (DECISIONS 129)
    entered = [h["entered_at"] for h in flow["history"] if h["stage"] == stage][-1]
    for c in flow["confirmations"]:
        r = prompts.get(c["prompt_id"])
        if c["stage"] == stage and r and r["source"] == "user" and r["ts"] > entered:
            return True
    return False


def check_gate(depth: int, keep: bool) -> int:
    rc = 0
    for gated, d in CONFIGS:
        rc |= check_gate_once(gated, d or depth, keep)
    return rc


def check_gate_once(GATED: set, depth: int, keep: bool) -> int:
    work = Path(tempfile.mkdtemp(prefix="vds-formal-gate-"))
    project = work / "p"
    (project / "logs").mkdir(parents=True)
    shutil.copy(REPO / "templates/workflow_state.json", project / "logs/workflow_state.json")
    saved_rules = dict(check_stage.RULES)
    check_stage.RULES.clear()
    for s in GATED:
        check_stage.rule(s)(lambda ctx, s=s: [] if (ctx.project / f"gate_{s}").exists() else [f"gate_{s} missing"])

    class NS:
        pass

    def call(fn, **kw):
        a = NS()
        for k, v in kw.items():
            setattr(a, k, v)
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                return fn(project, a)
            except state.StateError:
                return None

    call(state.cmd_new_flow, entry="A", flow="a1", parent=None)
    counter = itertools.count()

    def prompt(source_text: str) -> None:
        pid = f"p{next(counter)}"
        run_hook("log_prompt", {"session_id": "f", "cwd": str(project), "hook_event_name": "UserPromptSubmit", "prompt": source_text, "prompt_id": pid})

    def records() -> list[dict]:
        p = project / state.PROMPTS_REL
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def act(name: str) -> None:
        flow = state.load_state(project)["flows"]["a1"]
        if name == "user_prompt":
            prompt("looks good, continue")
        elif name == "system_prompt":
            prompt("<task-notification>agent finished</task-notification>")
        elif name.startswith("confirm"):
            recs = records()
            pick = {"confirm_latest_user": [r for r in recs if r["source"] == "user"][-1:],
                    "confirm_latest_system": [r for r in recs if r["source"] == "system"][-1:],
                    "confirm_oldest": recs[:1]}[name]
            if pick:
                call(state.cmd_confirm, flow="a1", prompt_id=pick[0]["prompt_id"], decision="ok")
        elif name == "open_gate":
            (project / f"gate_{flow['stage']}").write_text("")
        elif name == "advance":
            call(state.cmd_advance, flow="a1")

    files = [project / state.STATE_REL, project / state.PROMPTS_REL]
    gate_files = lambda: sorted(p.name for p in project.glob("gate_*"))

    def snapshot():
        return ([f.read_text() if f.exists() else None for f in files], gate_files(), next(counter))

    def restore(snap):
        nonlocal counter
        texts, gates, n = snap
        for f, t in zip(files, texts):
            if t is None:
                f.unlink(missing_ok=True)
            else:
                f.write_text(t)
        for p in project.glob("gate_*"):
            p.unlink()
        for g in gates:
            (project / g).write_text("")
        counter = itertools.count(n)

    def key():
        """Canonical form of the explored state: timestamps -> ranks, prompt ids -> order."""
        st = json.loads(files[0].read_text())
        recs = records()
        stamps = sorted({h["entered_at"] for f in st["flows"].values() for h in f["history"]} | {r["ts"] for r in recs})
        rank = {t: i for i, t in enumerate(stamps)}
        ids = {r["prompt_id"]: i for i, r in enumerate(recs)}
        f = st["flows"]["a1"]
        return json.dumps([
            f["stage"],
            [(h["stage"], rank[h["entered_at"]]) for h in f["history"]],
            [(c["stage"], ids.get(c["prompt_id"])) for c in f["confirmations"]],
            [(r["source"], rank[r["ts"]]) for r in recs],
            gate_files(),
        ])

    explored = 0
    violation = None
    seen: dict[str, int] = {}

    def dfs(trace: list[str], d: int) -> None:
        nonlocal explored, violation
        if violation or d == depth:
            return
        k = key()
        if seen.get(k, -1) >= depth - d:
            return
        seen[k] = depth - d
        for name in ACTIONS:
            if name.endswith("_prompt") and len(records()) >= MAX_PROMPTS:
                continue
            snap = snapshot()
            pre = state.load_state(project)
            pre_flow = pre["flows"]["a1"]
            pre_check = check_stage.check(project, "a1", data=json.loads(json.dumps(pre)))
            act(name)
            explored += 1
            post_flow = state.load_state(project)["flows"]["a1"]
            t = trace + [name]
            s0, s1 = pre_flow["stage"], post_flow["stage"]
            if s0 != s1:
                order = state.STAGES["A"]
                if name != "advance" or not pre_check["passed"]:
                    violation = (t, f"stage moved {s0}->{s1} by {name} with check passed={pre_check['passed']}")
                elif order.index(s1) != order.index(s0) + 1:
                    violation = (t, f"stage skipped {s0}->{s1}")
                elif s0 not in GATED:
                    violation = (t, f"left stage {s0}, which has no registered rule")
                elif state.is_review_stage(pre_flow, s0) and not confirmation_ok_independent(project, post_flow, s0):
                    violation = (t, f"left review stage {s0} without a user confirmation recorded after it began")
                reached.add(s1)
            if violation:
                return
            dfs(t, d + 1)
            restore(snap)

    reached = {"0"}
    base = snapshot()
    dfs([], 0)
    restore(base)
    check_stage.RULES.clear()
    check_stage.RULES.update(saved_rules)
    print(json.dumps({"property": "gate", "gated_stages": sorted(GATED), "depth": depth, "steps_explored": explored, "distinct_states": len(seen),
                      "stages_reached": sorted(reached), "violations": 1 if violation else 0}))
    if violation:
        trace, why = violation
        print("VIOLATION gate:", why)
        print("  counterexample:", " -> ".join(trace))
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if violation else 0


# ------------------------------------------------------------------ once

ONCE_FIXTURE = r"""
import json, sys, joblib, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, sys.argv[2] + "/skills/model-training/scripts")
import train
p = Path(sys.argv[1])
rng = np.random.default_rng(0)
X = pd.DataFrame(rng.normal(size=(400, 4)), columns=list("abcd"))
y = np.where(X.a + rng.normal(0, .5, 400) > 0, "yes", "no")
df = X.assign(label=y)
for d in ("data/holdout/a1", "data/interim/a1", "experiments/a1", "checkpoints/a1/round_01", "src", "logs", "reports"):
    (p / d).mkdir(parents=True, exist_ok=True)
df.iloc[:300].to_parquet(p / "data/interim/a1/train.parquet", index=False)
df.iloc[300:].to_parquet(p / "data/holdout/a1/test.parquet", index=False)
import hashlib
h = hashlib.sha256((p / "data/holdout/a1/test.parquet").read_bytes()).hexdigest()
rec = {"train_file": "data/interim/a1/train.parquet", "test_sha256": h, "method": "random"}
(p / "data/holdout/a1/split.json").write_text(json.dumps(rec))
(p / "src/predict.py").write_text("import argparse, joblib, pandas as pd\nap=argparse.ArgumentParser()\nfor k in ('--input','--output','--model','--state-dir'): ap.add_argument(k)\na=ap.parse_args()\nm=joblib.load(a.model)\nX=pd.read_parquet(a.input)[m['features']]\nout=pd.DataFrame({'prediction': m['model'].predict(X)})\nfor i,c in enumerate(m['model'].classes_): out['proba_'+str(c)]=m['model'].predict_proba(X)[:,i]\nout.to_parquet(a.output, index=False)\n")
from sklearn.linear_model import LogisticRegression
m = LogisticRegression().fit(df.iloc[:300][list("abcd")], df.iloc[:300].label)
joblib.dump({"model": m, "features": list("abcd"), "target": "label", "task_type": "binary"}, p / "checkpoints/a1/round_01/model.joblib")
(p / "experiments/a1/status.json").write_text(json.dumps({"best_checkpoint": "checkpoints/a1/round_01/model.joblib", "best_round": 1, "best_cv": 0.8}))
(p / "logs/smoke_a1.json").write_text(json.dumps({"ok": True, "src_hashes": train.src_hashes(p)}))
"""

# DECISIONS 134: an analysis flow picked in entry B recomputes an estimate on the confirmation set.
ONCE_FIXTURE_ANALYSIS = r"""
import json, sys, hashlib, numpy as np, pandas as pd
from pathlib import Path
p = Path(sys.argv[1])
rng = np.random.default_rng(0)
x = rng.normal(size=400)
df = pd.DataFrame({"x": x, "spend": x + rng.normal(size=400)})
for d in ("data/holdout/a1", "data/interim/a1", "src", "logs", "reports"):
    (p / d).mkdir(parents=True, exist_ok=True)
df.iloc[:300].to_parquet(p / "data/interim/a1/train.parquet", index=False)
df.iloc[300:].to_parquet(p / "data/holdout/a1/test.parquet", index=False)
h = hashlib.sha256((p / "data/holdout/a1/test.parquet").read_bytes()).hexdigest()
(p / "data/holdout/a1/split.json").write_text(json.dumps({"train_file": "data/interim/a1/train.parquet", "test_sha256": h, "method": "parent_confirmation_set"}))
(p / "src/analyze.py").write_text("import argparse, json, pandas as pd\nap=argparse.ArgumentParser()\nap.add_argument('--input'); ap.add_argument('--output')\na=ap.parse_args()\nd=pd.read_parquet(a.input)\njson.dump({'estimates': {'r': {'value': float(d.x.corr(d.spend)), 'n': len(d)}}}, open(a.output, 'w'))\n")
"""
ONCE_KINDS = {
    "model": (ONCE_FIXTURE, None, "tabular",
              {"goal": "g", "task_type": "binary", "target": "label", "positive_class": "yes", "metric": "roc_auc",
               "direction": "max", "success_threshold": 0.7, "constraints": ["none"], "max_rounds": 10}),
    "analysis": (ONCE_FIXTURE_ANALYSIS, "b1", "analysis",
                 {"goal": "g", "task_type": "analysis", "target": "spend", "metric": None, "estimate": "r",
                  "direction": "max", "success_threshold": 0.3, "constraints": ["none"], "max_rounds": 10}),
}


def check_once(data_python: str, procs: int, rounds: int, mutant: str | None, keep: bool) -> int:
    """Concurrent evaluate_holdout.py calls on one flow: at most one may use the test set.

    Not exhaustive: real processes, real file lock, `procs` callers released together, `rounds` times.
    """
    import subprocess
    import time
    script = REPO / "scripts" / "evaluate_holdout.py"
    work = Path(tempfile.mkdtemp(prefix="vds-formal-once-"))
    if mutant == "no-lock":
        patched_dir = work / "plugin_scripts"
        shutil.copytree(REPO / "scripts", patched_dir)
        src = (patched_dir / "evaluate_holdout.py").read_text()
        assert "fcntl.flock(lock, fcntl.LOCK_EX)" in src
        (patched_dir / "evaluate_holdout.py").write_text(src.replace("fcntl.flock(lock, fcntl.LOCK_EX)", "pass"))
        # keep PLUGIN_ROOT pointing at the real plugin for imports of skills/
        txt = (patched_dir / "evaluate_holdout.py").read_text().replace(
            "PLUGIN_ROOT = Path(__file__).resolve().parent.parent", f"PLUGIN_ROOT = Path({str(REPO)!r})")
        (patched_dir / "evaluate_holdout.py").write_text(txt)
        script = patched_dir / "evaluate_holdout.py"
    violations = 0
    detail = []
    for r, kind in [(r, k) for r in range(rounds) for k in ONCE_KINDS]:
        fixture, parent, route, brief = ONCE_KINDS[kind]
        project = work / f"p{r}-{kind}"
        (project / "logs").mkdir(parents=True)
        shutil.copy(REPO / "templates/workflow_state.json", project / "logs/workflow_state.json")
        (project / "task_brief.md").write_text("<!-- vds-brief:begin -->\n```json\n" + json.dumps(brief) + "\n```\n<!-- vds-brief:end -->\n")
        st = json.loads((project / "logs/workflow_state.json").read_text())
        if parent:
            st["flows"][parent] = {"entry": "B", "parent": None, "stage": "done", "route": None, "artifacts": {}, "confirmations": [],
                                   "decisions": [], "history": []}
        st["flows"]["a1"] = {"entry": "A", "parent": parent, "stage": "7", "route": route, "artifacts": {}, "confirmations": [],
                             "decisions": [], "history": [{"stage": "7", "entered_at": "1970"}]}
        (project / "logs/workflow_state.json").write_text(json.dumps(st))
        fx = subprocess.run([data_python, "-c", fixture, str(project), str(REPO)], capture_output=True, text=True)
        if fx.returncode:
            print("fixture failed:", fx.stderr[-800:])
            return 1
        go = time.time() + 2.0
        waiter = f"import time,subprocess,sys; time.sleep(max(0,{go}-time.time())); sys.exit(subprocess.run([{data_python!r},{str(script)!r},'--flow','a1','--project',{str(project)!r}],capture_output=True).returncode)"
        ps = [subprocess.Popen([sys.executable, "-c", waiter]) for _ in range(procs)]
        codes = [p.wait() for p in ps]
        recs = [json.loads(l) for l in (project / "logs/holdout_access.jsonl").read_text().splitlines() if l.strip()]
        started = sum(r_.get("status") == "started" for r_ in recs)
        ok_runs = codes.count(0)
        bad = started != 1 or ok_runs != 1
        violations += bad
        detail.append({"round": r, "kind": kind, "exit_codes": codes, "started_records": started})
        if bad:
            print(f"VIOLATION once: round {r} ({kind}): {started} 'started' records and {ok_runs} successful calls from {procs} concurrent callers")
    print(json.dumps({"property": "once", "procs": procs, "rounds": rounds, "violations": violations, "detail": detail}))
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    return 1 if violations else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bounded exhaustive checks of the vibe-data-sci guards and stage gate.")
    ap.add_argument("which", nargs="?", default="all", choices=["alias", "gate", "once", "all"])
    ap.add_argument("--data-python", default=str(Path.home() / ".cache/vibe-data-sci/py312/bin/python"),
                    help="interpreter with pandas and scikit-learn for the once property")
    ap.add_argument("--procs", type=int, default=6)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--depth", type=int, default=10, help="max action sequence length for the gate property (default 10)")
    ap.add_argument("--mutant", choices=sorted(MUTANTS), help="check a deliberately broken variant; the check must fail")
    ap.add_argument("--keep", action="store_true", help="keep the temp projects")
    a = ap.parse_args()
    apply_mutant(a.mutant)
    rc = 0
    if a.which in ("alias", "all"):
        rc |= check_alias(a.keep)
    if a.which in ("gate", "all") and a.mutant != "no-lock":
        rc |= check_gate(a.depth, a.keep)
    if a.which in ("once", "all") and a.mutant not in ("no-casefold", "no-realpath", "ignore-ts", "ignore-source", "open-empty-stage"):
        rc |= check_once(a.data_python, a.procs, a.rounds, a.mutant, a.keep)
    return rc


if __name__ == "__main__":
    sys.exit(main())
