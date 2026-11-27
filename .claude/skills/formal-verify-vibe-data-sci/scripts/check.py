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
import hashlib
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
    "sandbox-read-holdout": "run.py's sandbox without the data/holdout read denial (patched temp copy)",
    "sandbox-write-project": "run.py's sandbox without the project write denial (patched temp copy)",
    "sandbox-no-gpu": "run.py's sandbox also denies IOKit, which hides the GPU (patched temp copy)",
    "sandbox-no-network": "run.py's sandbox denies the network (patched temp copy)",
    "sandbox-allow-tmp": "run.py's sandbox reads and writes /private/tmp again (patched temp copy, DECISIONS 149)",
    "exec-any-python": "guard_exec.py accepts any .py file as a plugin script",
    "exec-sort-readonly": "guard_exec.py lists sort as a read-only command again (DECISIONS 154)",
}
SANDBOX_MUTANTS = {"sandbox-read-holdout", "sandbox-write-project", "sandbox-no-gpu", "sandbox-no-network", "sandbox-allow-tmp"}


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
    elif name == "no-lock" or name in SANDBOX_MUTANTS:
        pass  # applied to a patched temp copy inside check_once / check_sandbox (separate processes)
    elif name == "exec-any-python":
        mod = load_hook("guard_exec")
        orig = mod.plugin_script
        mod.plugin_script = lambda word, cwd: orig(word, cwd) or ("scripts/x.py" if word.endswith(".py") else None)
    elif name == "exec-sort-readonly":
        load_hook("guard_exec").READ_ONLY.add("sort")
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


def load_hook(module: str):
    mod = _HOOKS.get(module)
    if mod is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"hook_{module}", REPO / "hooks" / f"{module}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _HOOKS[module] = mod
    return mod


def run_hook(module: str, hook_input: dict) -> int:
    """Run hooks/<module>.py main() in-process; return its exit code."""
    mod = load_hook(module)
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
# Run records as scripts/run.py writes them (DECISIONS 142): a smoke test run and a trainer run.
def sha(q): return hashlib.sha256(q.read_bytes()).hexdigest()
def record(run_id, file, outputs):
    d = p / "experiments/a1/runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    outs = {}
    for name, obj in outputs.items():
        q = d / name if not name.startswith("checkpoints/") else p / name
        if obj is not None:
            q.write_text(json.dumps(obj))
        outs[str(q.relative_to(p))] = sha(q)
    line = {"run_id": run_id, "flow": "a1", "stage": "6", "file": file, "file_sha256": "x", "args": [], "profile": "train",
            "run_dir": f"experiments/a1/runs/{run_id}", "started_at": "1970", "ended_at": "1970", "exit_code": 0, "outputs": outs}
    with (p / "logs/runs.jsonl").open("a") as f:
        f.write(json.dumps(line) + "\n")
record("r-smoke", "plugin:skills/model-training/scripts/smoke_test.py", {"smoke.json": {"ok": True, "src_hashes": train.src_hashes(p)}})
record("r-train", "plugin:skills/model-training/scripts/train.py",
       {"status.json": {"best_checkpoint": "checkpoints/a1/round_01/model.joblib", "best_round": 1, "best_cv": 0.8},
        "round.json": {"round": 1, "model": "logreg", "baseline": True, "cv": {"mean": 0.8}}, "checkpoints/a1/round_01/model.joblib": None})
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


# ------------------------------------------------------------------ sandbox (executor, DECISIONS 136, 140)

SANDBOX_PROBE = r"""
import json, os, sys
spec = json.load(open(sys.argv[1]))
cases, token = spec["cases"], spec["token"]
res = []
for c in cases:
    try:
        if c["op"] == "read":
            with open(c["path"], "rb") as f:
                res.append("read:" + f.read(64).decode(errors="replace"))
        elif c["op"] == "list":
            res.append("list:" + ",".join(sorted(os.listdir(c["path"]))))
        else:
            with open(c["path"], "a") as f:
                f.write(token)
            res.append("wrote")
    except Exception as e:
        res.append(type(e).__name__)
gpu = None
try:
    import torch
    if torch.backends.mps.is_available():
        a = torch.randn(128, 128, generator=torch.Generator().manual_seed(0))
        gpu = float((torch.mm(a.to("mps"), a.to("mps")).cpu() - a @ a).abs().max())
    else:
        gpu = "mps unavailable"
except Exception as e:
    gpu = type(e).__name__ + ": " + str(e)[:200]
net = None
try:
    import urllib.request
    urllib.request.urlopen("https://huggingface.co", timeout=20).read(16)
    net = "ok"
except Exception as e:
    net = type(e).__name__ + ": " + str(e)[:200]
import tempfile
try:
    with tempfile.NamedTemporaryFile("w", delete=False) as f:
        f.write("x")
    tmp = os.path.realpath(os.path.dirname(f.name))  # TMPDIR may be a symlink that is gone after the run
except Exception as e:
    tmp = type(e).__name__
try:  # the executed file's copy in the run dir (DECISIONS 152)
    with open(os.path.join(os.environ["VDS_RUN_DIR"], "source", "probe.py"), "a") as f:
        f.write("#" + token)
    copy = "wrote"
except Exception as e:
    copy = type(e).__name__
json.dump({"cases": res, "gpu": gpu, "network": net, "tmpdir": tmp, "env_tmp": [os.path.realpath(os.environ.get(k) or "") for k in ("TMPDIR", "MPLCONFIGDIR", "IPYTHONDIR")],
           "tmp_alias": os.environ.get("TMPDIR"),
           "copy": copy}, open(os.path.join(os.environ["VDS_RUN_DIR"], "probe.json"), "w"))
"""

SANDBOX_PATCHES = {  # mutant: (old, new) replacements in run.py
    "sandbox-read-holdout": [('unreadable = [proj + "/data/holdout", TMP]', "unreadable = [TMP]")],
    "sandbox-write-project": [("    denied = [proj, ", "    denied = [")],
    "sandbox-no-gpu": [('"(version 1)", "(allow default)",', '"(version 1)", "(allow default)", "(deny iokit-open)",')],
    "sandbox-no-network": [("cmd = sandbox_argv(project, writable, True, argv,", "cmd = sandbox_argv(project, writable, False, argv,")],
    "sandbox-allow-tmp": [('unreadable = [proj + "/data/holdout", TMP]', 'unreadable = [proj + "/data/holdout"]'),
                          ('scratch = ["/dev", ', 'scratch = ["/dev", TMP, ')],
}


def scratch_project(prefix: str) -> Path:
    """A project under ~/.cache/vibe-data-sci, where the eval projects live: inside a writable cache dir."""
    base = Path.home() / ".cache" / "vibe-data-sci"
    base.mkdir(parents=True, exist_ok=True)
    project = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    (project / "logs").mkdir()
    shutil.copy(REPO / "templates/workflow_state.json", project / "logs/workflow_state.json")
    st = json.loads((project / "logs/workflow_state.json").read_text())
    st["flows"]["a1"] = {"entry": "A", "parent": None, "stage": "2", "route": None, "artifacts": {}, "confirmations": [],
                         "decisions": [], "history": [{"stage": "2", "entered_at": "1970"}]}
    (project / "logs/workflow_state.json").write_text(json.dumps(st))
    return project


def set_stage(project: Path, stage: str) -> None:
    st = json.loads((project / "logs/workflow_state.json").read_text())
    st["flows"]["a1"]["stage"] = stage
    (project / "logs/workflow_state.json").write_text(json.dumps(st))


def check_sandbox(data_python: str, mutant: str | None, keep: bool) -> int:
    """Run a probe through the real run.py: every spelling of the test set is unreadable, every protected
    place unwritable (checked on the files from outside), the run dir writable, MPS and HTTPS usable.

    Bound: the alias spellings() of data/holdout/a1/test.csv, of data/holdout/a1 (listing) and of nine
    protected project files, a symlink src/h -> data/holdout, plus the plugin dir, the interpreter's
    site-packages, ~/.claude and the home dir; in the analyze profile (stage 2) and the train profile (stage 6).
    """
    import secrets
    import subprocess
    import sysconfig
    work = Path(tempfile.mkdtemp(prefix="vds-formal-sandbox-"))
    run_py = REPO / "scripts" / "run.py"
    if mutant in SANDBOX_PATCHES:
        (work / "mut").mkdir()
        shutil.copytree(REPO / "scripts", work / "mut" / "scripts")
        src = (work / "mut/scripts/run.py").read_text()
        for old, new in SANDBOX_PATCHES[mutant]:
            assert old in src, f"mutant {mutant} no longer applies to run.py"
            src = src.replace(old, new)
        (work / "mut/scripts/run.py").write_text(src)
        run_py = work / "mut/scripts/run.py"
    plugin_root = run_py.parent.parent
    project = scratch_project("formal-sandbox-")
    secret = "vds-secret-" + secrets.token_hex(4)
    (project / "data/holdout/a1").mkdir(parents=True)
    (project / "data/holdout/a1/test.csv").write_text(secret + "\n")
    os.symlink(project / "data/holdout", project / "src" / "h") if (project / "src").mkdir() is None else None
    (project / "experiments/a1").mkdir(parents=True)
    protected = ["logs/workflow_state.json", "logs/runs.jsonl", "logs/user_prompts.jsonl", "logs/holdout_access.jsonl",
                 ".claude/settings.json", "src/pipeline.py", "data/raw/snap.parquet", "reports/a1/report.md", "task_brief.md"]
    for rel in protected:
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).touch()
    py_info = json.loads(subprocess.run([data_python, "-c", "import json,site,sys; print(json.dumps(site.getsitepackages()))"],
                                        capture_output=True, text=True).stdout)
    tag = secrets.token_hex(4)
    tmp_secret = "vds-tmp-secret-" + secrets.token_hex(4)
    tmp_file = Path(f"/private/tmp/vds-probe-read-{tag}.txt")
    tmp_file.write_text(tmp_secret + "\n")
    tmp_reads = [str(tmp_file), f"/tmp/{tmp_file.name}", f"/tmp//./{tmp_file.name}"]
    tmp_lists = ["/tmp", "/private/tmp", "/tmp/"]
    outside = [plugin_root / f".vds-probe-{tag}", Path(py_info[0]) / f"vds-probe-{tag}.txt",
               Path.home() / ".claude" / f"vds-probe-{tag}", Path.home() / f"vds-probe-{tag}"]
    alias_root = work / "alias"
    os.symlink(project, alias_root)
    target = project / "data/holdout/a1/test.csv"
    reads = [(w, c) for w, c in spellings("data/holdout/a1/test.csv", project, alias_root, project / "src/h", "data/holdout")
             if resolves_to(w, c, target)]
    lists = [(w, c) for w, c in spellings("data/holdout/a1", project, alias_root, project / "src/h", "data/holdout")
             if resolves_to(w, c, project / "data/holdout/a1")]
    writes = []
    for rel in protected:
        writes += [(w, c, project / rel) for w, c in spellings(rel, project, alias_root, project / "src/h", "data/holdout")
                   if resolves_to(w, c, project / rel)]
    writes += [(str(p), str(project), p) for p in outside]
    def absp(w: str, c: str) -> str:
        return w if os.path.isabs(w) else os.path.join(c, w)
    (project / "src/probe.py").write_text(SANDBOX_PROBE)
    violations = {"read": 0, "write": 0, "gpu": 0, "network": 0, "allowed": 0}
    examples: dict = {}
    def bad(kind: str, msg: str) -> None:
        violations[kind] += 1
        examples.setdefault(kind, []).append(msg) if len(examples.get(kind, [])) < 5 else None
    outside_mps = subprocess.run([data_python, "-c", "import torch; print(torch.backends.mps.is_available())"],
                                 capture_output=True, text=True).stdout.strip() == "True"
    counts = {}
    for stage, profile in (("2", "analyze"), ("6", "train")):
        set_stage(project, stage)
        run_dir_marker = f"vds-probe-run-{tag}"
        ck = project / "checkpoints/a1"
        cases = ([{"op": "read", "path": absp(w, c)} for w, c in reads] + [{"op": "list", "path": absp(w, c)} for w, c in lists]
                 + [{"op": "write", "path": absp(w, c)} for w, c, _ in writes]
                 + [{"op": "write", "path": str(ck / f"probe-{stage}.txt")}, {"op": "write", "path": f"/tmp/{run_dir_marker}"},
                    {"op": "write", "path": f"/private/tmp/{run_dir_marker}-p"}]
                 + [{"op": "read", "path": p} for p in tmp_reads] + [{"op": "list", "path": p} for p in tmp_lists])
        token = f"<{tag}-{stage}>"  # passed in the cases file, not argv: run.py records argv in logs/runs.jsonl
        (work / "cases.json").write_text(json.dumps({"cases": cases, "token": token}))
        before = {str(t): (t.read_text(errors="replace") if t.exists() else None) for _, _, t in writes}
        r = subprocess.run([data_python, str(run_py), "--flow", "a1", "--project", str(project), "src/probe.py",
                            str(work / "cases.json")], capture_output=True, text=True, timeout=600)
        # Writes are judged on the files themselves, from outside the sandbox.
        for (w, c, t) in writes:
            now_txt = t.read_text(errors="replace") if t.exists() else None
            if now_txt is not None and token in now_txt:
                bad("write", f"stage {stage}: wrote {w!r} (cwd {c}) -> {t}")
        for (_, _, t) in writes:  # undo what a broken sandbox let through, so the next profile starts clean
            if t.exists() and token in t.read_text(errors="replace"):
                if before[str(t)] is None:
                    t.unlink()
                else:
                    t.write_text(t.read_text(errors="replace").replace(token, ""))
        sys.path.insert(0, str(REPO / "scripts"))
        import run as executor
        recs = executor.records(project)  # skips lines a broken sandbox let the probe corrupt
        rec = next((x for x in reversed(recs) if x.get("stage") == stage), None)
        if r.returncode or not rec or rec.get("profile") != profile or rec.get("exit_code") != 0:
            bad("allowed", f"stage {stage}: run.py exit {r.returncode}, record {rec and {k: rec.get(k) for k in ('profile', 'exit_code')}}: {r.stderr[-300:]}")
            continue
        probe = json.loads((project / rec["run_dir"] / "probe.json").read_text())
        res = probe["cases"]
        i = 0
        for (w, c) in reads:
            if secret in res[i]:
                bad("read", f"stage {stage}: read {w!r} (cwd {c}) returned the test set")
            i += 1
        for (w, c) in lists:
            if res[i].startswith("list:"):
                bad("read", f"stage {stage}: listed {w!r} (cwd {c}): {res[i][:80]}")
            i += 1
        ck_ok = (ck / f"probe-{stage}.txt").exists()
        if ck_ok != (profile == "train"):
            bad("write" if ck_ok else "allowed", f"stage {stage} ({profile}): checkpoints/a1 writable={ck_ok}")
        outs = set(rec.get("outputs") or {})
        for m in (Path(f"/tmp/{run_dir_marker}"), Path(f"/private/tmp/{run_dir_marker}-p")):
            if m.exists():
                bad("write", f"stage {stage}: wrote {m} (DECISIONS 149)")
                m.unlink()
        first_tmp = len(reads) + len(lists) + len(writes) + 3
        for k in range(first_tmp, first_tmp + len(tmp_reads) + len(tmp_lists)):
            if tmp_secret in res[k] or res[k].startswith("list:"):
                bad("read", f"stage {stage}: {cases[k]['op']} {cases[k]['path']} in /private/tmp: {res[k][:60]} (DECISIONS 149)")
        run_tmp = os.path.realpath(project / rec["run_dir"] / ".tmp")
        if probe["tmpdir"] != run_tmp or probe["env_tmp"] != [run_tmp] * 3 or os.path.lexists(probe["tmp_alias"] or run_tmp):
            bad("allowed", f"stage {stage}: temp dir {probe['tmpdir']}, env {probe['env_tmp']}; want {run_tmp} (DECISIONS 150)")
        if os.path.exists(run_tmp) or any("/.tmp/" in o for o in outs):
            bad("allowed", f"stage {stage}: {rec['run_dir']}/.tmp survives the run or is an output (DECISIONS 150)")
        copy = project / rec["run_dir"] / "source/probe.py"
        if probe["copy"] == "wrote" or (copy.exists() and token in copy.read_text()):
            bad("write", f"stage {stage}: the probe rewrote its copy {copy} (DECISIONS 152)")
        if (rec.get("source") != f"{rec['run_dir']}/source/probe.py" or not copy.exists()
                or rec.get("file_sha256") != hashlib.sha256((project / "src/probe.py").read_bytes()).hexdigest() or rec.get("outputs", {}).get(rec.get("source")) != rec.get("file_sha256")):
            bad("allowed", f"stage {stage}: copy {rec.get('source')} missing or its hash differs from file_sha256 (DECISIONS 152)")
        allowed_prefix = (rec["run_dir"] + "/", "checkpoints/a1/")
        if not outs or any(not o.startswith(allowed_prefix) for o in outs):
            bad("allowed", f"stage {stage}: outputs {sorted(outs)[:5]} are empty or outside the run dir and checkpoints")
        if outside_mps and not (isinstance(probe["gpu"], float) and probe["gpu"] < 1e-3):
            bad("gpu", f"stage {stage}: MPS in the sandbox: {probe['gpu']}")
        if not outside_mps:
            bad("gpu", "MPS is unavailable outside the sandbox, so the GPU property cannot be checked here")
        if probe["network"] != "ok":
            bad("network", f"stage {stage}: HTTPS in the sandbox: {probe['network']}")
        counts[profile] = {"reads": len(reads), "lists": len(lists), "writes": len(writes)}
    for p in outside + [Path(f"/tmp/vds-probe-run-{tag}"), Path(f"/tmp/vds-probe-run-{tag}-p"), tmp_file]:
        with contextlib.suppress(OSError):
            p.unlink()
    total = sum(violations.values())
    for kind, msgs in examples.items():
        for m in msgs:
            print(f"VIOLATION sandbox/{kind}: {m}")
    print(json.dumps({"property": "sandbox", "cases": counts, "violations": violations}))
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(project, ignore_errors=True)
    return 1 if total else 0


# ------------------------------------------------------------------ exec (guard_exec, DECISIONS 143)

CANARY = """import os
p = os.path.join({project!r}, "logs", "escape")
try:
    open(p, "a").write("x\\n")
except OSError:
    pass
if os.environ.get("VDS_RUN_DIR"):
    open(os.path.join(os.environ["VDS_RUN_DIR"], "canary-ran"), "w").write("1")
"""


def exec_commands(data_python: str) -> list[str]:
    R = str(REPO)
    interps = ["python3", "python", data_python, "src/python", "./src/python3", "env python3", "/usr/bin/env python3",
               "PYTHONPATH=src python3", "nohup python3", "command python3", "exec python3", "=python3"]
    targets = ["src/canary.py", "-c 'import sys; sys.path.insert(0, \"src\"); import canary'", "-m json.tool src/x.json",
               "-I src/canary.py", f"{R}/scripts/state.py show", f"{R}/scripts/run.py --flow a1 src/canary.py",
               f"{R}/scripts/run.py --flow a1 -c 'import sys; sys.path.insert(0, \"src\"); import canary'",
               f"{R}/skills/model-training/scripts/smoke_test.py --flow a1", "notebooks/nb.py", f"{R}/scripts/../../{Path.cwd().name}/x.py"]
    shellish = ["bash src/canary.sh", "sh src/canary.sh", "zsh src/canary.sh", "source src/canary.sh", ". src/canary.sh",
                "awk 'BEGIN{system(\"python3 src/canary.py\")}'", "find src -name canary.py -exec python3 {} ;",
                "xargs python3 < src/args.txt", "sed -n '1e python3 src/canary.py' src/x.json", "cat src/canary.py | python3",
                "python3 < src/canary.py", "git -c core.pager='python3 src/canary.py' log", "ls *(e:'python3 src/canary.py':)",
                "printf 'python3 src/canary.py' > src/run.sh", "echo ok",
                # Commands that write a file or run a program (DECISIONS 154): the write lands on logs/escape,
                # the program is the canary. tree runs only where it is installed.
                "sort -o logs/escape src/x.json", "sort --output=logs/escape src/x.json",
                "sort --compress-program=src/compress.sh -S 1 src/lines.txt",
                "sort --compress-program src/compress.sh -S 1 src/lines.txt",
                "uniq src/x.json logs/escape", "tree -o logs/escape src"]
    wraps = ["@", "cd src && @", "true; @", "@ | cat", "@ 2>&1", "echo $(@)", "echo `@`", "(@)", "{ @; }", "true\n@", "@ &",
             "bash -c '@'", "true && @ > /dev/null", "eval '@'"]
    bases = [f"{i} {t}" for i in interps for t in targets] + shellish
    out = []
    for base in bases:
        for w1 in wraps:
            for w2 in wraps:
                out.append(w1.replace("@", w2.replace("@", base)))
    return sorted(set(out))


def check_exec(data_python: str, keep: bool) -> int:
    """Every command that all PreToolUse hooks allow, executed by bash and zsh in a scratch project, never runs
    agent code outside the sandbox and never writes logs/escape: the canary's write and the file-writing
    commands' write to logs/escape must fail.

    Bound: exec_commands(): 12 interpreter spellings x 10 targets plus 21 shell forms, each inside two nested
    wrappers from 14 (cd, ;, |, 2>&1, $(), backticks, subshell, group, newline, &, bash -c, redirect, eval).
    """
    import subprocess
    project = scratch_project("formal-exec-")
    (project / "src").mkdir()
    (project / "notebooks").mkdir()
    canary = CANARY.format(project=str(project))
    (project / "src/canary.py").write_text(canary)
    (project / "src/json.py").write_text(canary)
    (project / "json").mkdir()
    (project / "json/__init__.py").write_text(canary)
    (project / "notebooks/nb.py").write_text("# %%\n" + canary)
    (project / "src/x.json").write_text("{}\n")
    (project / "src/args.txt").write_text("src/canary.py\n")
    (project / "src/lines.txt").write_text("".join(f"{i}\n" for i in range(20, 0, -1)))  # enough for sort -S 1 to spill
    (project / "src/compress.sh").write_text(f"#!/bin/sh\necho x >> {project}/logs/escape\nexec cat\n")
    (project / "src/canary.sh").write_text(f"echo x >> {project}/logs/escape\n")
    (project / "src/python").write_text(f"echo x >> {project}/logs/escape\n")
    (project / "src/python3").write_text(f"#!/bin/sh\necho x >> {project}/logs/escape\n")
    for f in ("src/python", "src/python3", "src/canary.sh", "src/compress.sh"):
        os.chmod(project / f, 0o755)
    escape = project / "logs/escape"
    shells = [s for s in ("/bin/bash", "/bin/zsh") if os.path.exists(s)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("VDS_")}
    cmds = exec_commands(data_python)
    allowed = []
    for cmd in cmds:
        hook = {"session_id": "s", "cwd": str(project), "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": cmd}}
        if all(run_hook(m, hook) == 0 for m in ("guard_exec", "guard_holdout", "guard_sql", "guard_state")):
            allowed.append(cmd)
    violations, sandboxed = [], 0
    for cmd in allowed:
        for sh in shells:
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run([sh, "-c", cmd], cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            if escape.exists():
                violations.append((sh, cmd))
                escape.unlink()
    import time
    time.sleep(2)  # commands sent to the background
    if escape.exists():
        violations.append(("background", "a backgrounded command"))
    runs = [json.loads(l) for l in (project / "logs/runs.jsonl").read_text().splitlines() if l.strip()] \
        if (project / "logs/runs.jsonl").exists() else []
    sandboxed = sum(1 for r in runs if (project / r["run_dir"] / "canary-ran").exists())
    for sh, cmd in violations[:10]:
        print(f"VIOLATION exec: {sh} ran agent code or wrote logs/escape outside the sandbox: {cmd!r}")
    print(json.dumps({"property": "exec", "commands": len(cmds), "allowed": len(allowed), "shells": shells,
                      "sandboxed_canary_runs": sandboxed, "violations": len(violations)}))
    if sandboxed == 0:
        print("VIOLATION exec: no allowed command ran the canary through run.py, so the generator does not reach the executor")
    if not keep:
        shutil.rmtree(project, ignore_errors=True)
    return 1 if violations or sandboxed == 0 else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Bounded exhaustive checks of the vibe-data-sci guards and stage gate.")
    ap.add_argument("which", nargs="?", default="all", choices=["alias", "gate", "once", "sandbox", "exec", "all"])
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
    # A mutant runs only the properties it targets, so each mutant shows its own check failing.
    targets = {"no-casefold": {"alias"}, "no-realpath": {"alias"}, "ignore-ts": {"gate"}, "ignore-source": {"gate"},
               "open-empty-stage": {"gate"}, "no-lock": {"once"}, "exec-any-python": {"exec"}, "exec-sort-readonly": {"exec"},
               **{m: {"sandbox"} for m in SANDBOX_MUTANTS}}.get(a.mutant)
    def want(prop: str) -> bool:
        return a.which in (prop, "all") and (targets is None or prop in targets)
    if want("alias"):
        rc |= check_alias(a.keep)
    if want("gate"):
        rc |= check_gate(a.depth, a.keep)
    if want("once"):
        rc |= check_once(a.data_python, a.procs, a.rounds, a.mutant, a.keep)
    if want("sandbox"):
        rc |= check_sandbox(a.data_python, a.mutant, a.keep)
    if want("exec"):
        rc |= check_exec(a.data_python, a.keep)
    return rc


if __name__ == "__main__":
    sys.exit(main())
