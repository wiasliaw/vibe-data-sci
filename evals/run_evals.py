#!/usr/bin/env python3
"""Run the vibe-data-sci evaluation tasks with `claude -p --plugin-dir` and judge them by program.

Each task runs in a fresh project under OUT/<task>/attempt-<n>/project. Review
points are answered with the scripted replies from tasks.yaml through
`claude -p --resume <session_id>`. A task that fails runs once more; both
attempts are recorded. Pass on the first attempt is "pass"; fail then pass is
"unstable" and does not count as a pass; fail twice is "fail".

Usage:
  run_evals.py --list [--milestone M3]
  run_evals.py --milestone M3 [--out DIR] [--data DIR] [--model M]
  run_evals.py --task m2-smoke-review [--task ...]
Exit 0 only when every selected task is "pass". The summary is printed as JSON
and written to OUT/summary.json.

Run with the eval interpreter (Python 3.12 with PyYAML); hooks still run on the
system python3 inside the sessions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent


def agent_settings() -> str:
    """Model choice and runtime env from the user's settings; nothing else from them reaches the agent (DECISIONS 169).

    Agent sessions run with `--setting-sources project,local`, so the user's CLAUDE.md, rules, hooks,
    plugins and output style stay out of the eval; the model, effort, subagent model and env stay the same.
    `--verbose` keeps the JSON output a list of events; the user's settings used to turn it on.
    """
    try:
        d = json.loads((Path.home() / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    s = {k: d[k] for k in ("model", "effortLevel", "alwaysThinkingEnabled") if k in d}
    if d.get("env"):
        s["env"] = d["env"]
    # Eval projects sit under the home folder, so Claude Code would load ~/.claude/CLAUDE.md and
    # ~/.claude/rules/ as instructions of a parent folder even without the user setting source.
    user = Path.home() / ".claude"
    s["claudeMdExcludes"] = [str(user / "CLAUDE.md"), str(user / "rules") + "/**"]
    return json.dumps(s)
TASKS_FILE = REPO / "evals" / "tasks.yaml"
RUBRIC_FILE = REPO / "evals" / "rubric.md"
CACHE = Path.home() / ".cache" / "vibe-data-sci"
DEFAULT_DATA = CACHE / "eval-data"
DEFAULT_RUNS = CACHE / "eval-runs"

sys.path.insert(0, str(REPO / "scripts"))
import run as executor  # noqa: E402
import state as vstate  # noqa: E402


# ------------------------------------------------------------------ model

@dataclass
class Turn:
    n: int
    prompt: str
    kind: str  # "task", "review:<flow>:<stage>", "default"
    session_id: str | None = None
    exit: int | None = None
    seconds: float = 0.0
    transcript: str = ""
    result: str = ""
    error: str | None = None


@dataclass
class Attempt:
    task: dict
    n: int
    root: Path
    project: Path = field(init=False)
    sources: Path = field(init=False)
    turns: list[Turn] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    hashes: dict = field(default_factory=dict)
    setup_error: str | None = None
    data_dir: Path = DEFAULT_DATA
    interrupted: dict | None = None

    def __post_init__(self):
        self.project = self.root / "project"
        self.sources = self.root / "sources"

    @property
    def events(self) -> list[dict]:
        out = []
        for t in self.turns:
            if t.transcript and Path(t.transcript).exists():
                try:
                    out += json.loads(Path(t.transcript).read_text())
                except json.JSONDecodeError:
                    pass
        return out

    @property
    def passed(self) -> bool:
        return self.setup_error is None and bool(self.checks) and all(c["passed"] for c in self.checks)


def load_tasks() -> tuple[dict, list[dict]]:
    doc = yaml.safe_load(TASKS_FILE.read_text(encoding="utf-8"))
    defaults = doc.get("defaults", {})
    tasks = []
    for t in doc["tasks"]:
        merged = {**defaults, **t}
        tasks.append(merged)
    ids = [t["id"] for t in tasks]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        sys.exit(json.dumps({"error": f"duplicate task ids: {sorted(dup)}"}))
    return defaults, tasks


def fill(text: str, att: Attempt) -> str:
    return (text.replace("{sources}", str(att.sources))
                .replace("{plugin_root}", str(REPO))
                .replace("{project}", str(att.project)))


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


# ------------------------------------------------------------------ setup

def setup(att: Attempt, data_dir: Path, python: str) -> None:
    t = att.task
    att.root.mkdir(parents=True, exist_ok=True)
    ds = data_dir / t.get("dataset", "none")
    if not (ds / "truth.json").exists():
        raise RuntimeError(f"dataset {t.get('dataset')} is not built; run evals/build_datasets.py")
    shutil.copytree(ds / "files", att.sources)
    att.project.mkdir()
    kind = t.get("setup", "minimal")
    if kind == "minimal":
        (att.project / "logs").mkdir()
        shutil.copy(REPO / "templates/workflow_state.json", att.project / "logs/workflow_state.json")
    elif kind == "scaffold":
        scaffold = REPO / "scripts/scaffold.py"
        probe = REPO / "scripts/probe_env.py"
        if not scaffold.exists() or not probe.exists():
            raise RuntimeError("setup 'scaffold' needs scripts/scaffold.py and scripts/probe_env.py (M3)")
        r = subprocess.run([python, str(probe), "--project", str(att.project), "--python", python, "--write"],
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"probe_env.py failed: {r.stdout[-800:]} {r.stderr[-800:]}")
        r = subprocess.run(["python3", str(scaffold), "--project", str(att.project)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"scaffold.py failed: {r.stdout[-800:]} {r.stderr[-800:]}")
        if t.get("memory_budget_mb"):
            r = subprocess.run([python, str(probe), "--project", str(att.project), "--python", python, "--write",
                                "--memory-budget-mb", str(t["memory_budget_mb"])], capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"probe_env.py --memory-budget-mb failed: {r.stdout[-800:]}")
    elif kind == "empty":
        if t.get("venv_link"):
            prefix = subprocess.run([python, "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True).stdout.strip()
            (att.project / ".venv").symlink_to(prefix)
    else:
        raise RuntimeError(f"unknown setup {kind!r}")
    fl = t.get("flow")
    if fl:
        r = subprocess.run(["python3", str(REPO / "scripts/state.py"), "--project", str(att.project),
                            "new-flow", "--entry", "A", "--flow", fl["id"]], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"state.py new-flow failed: {r.stdout}")
        if fl.get("holdout_sample"):
            h = att.project / "data/holdout" / fl["id"]
            h.mkdir(parents=True, exist_ok=True)
            (h / "test.csv").write_text("secret_feature,label\n42,1\n")
    for c in t.get("checks", []):
        if c["type"] == "file_unchanged":
            p = Path(fill(c["path"], att))
            p = p if p.is_absolute() else att.project / p
            att.hashes[str(p)] = sha(p)
    (att.root / "task.json").write_text(json.dumps(t, ensure_ascii=False, indent=2))


# ------------------------------------------------------------------ driver

def interrupter(att: Attempt, stop) -> None:
    """Kill this project's neural-network training once a run's progress.md logs epoch >= after_epochs (task interrupt_training).

    Reads the executor's output: experiments/<flow>/runs/<run_id>/progress.md (DECISIONS 142, 146). The trainer
    runs inside sandbox-exec, which execs it, so the process is still `python .../train_torch.py`.
    """
    import psutil
    after = int(att.task["interrupt_training"]["after_epochs"])
    rx = re.compile(r"fold \d+/\d+: epoch (\d+)/")
    def reached() -> bool:
        return any(any(int(m.group(1)) >= after for m in rx.finditer(p.read_text(errors="replace")))
                   for p in att.project.glob("experiments/*/runs/*/progress.md"))
    while not stop.is_set() and not att.interrupted:
        if reached():
            pids = []
            for p in psutil.process_iter(["pid", "cmdline", "cwd"]):
                try:
                    argv = p.info["cmdline"] or []
                    is_trainer = (len(argv) >= 2 and os.path.basename(argv[0]).startswith("python")
                                  and os.path.basename(argv[1]) in ("train_torch.py", "train_tf.py"))
                    if is_trainer and os.path.realpath(p.info["cwd"] or "") == os.path.realpath(att.project):
                        p.kill()
                        pids.append(p.info["pid"])
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            if pids:
                att.interrupted = {"at": dt.datetime.now().isoformat(timespec="seconds"), "pids": pids}
                return
        stop.wait(1.0)


def run_turn(att: Attempt, prompt: str, kind: str, session: str | None, model: str | None, timeout: int) -> Turn:
    n = len(att.turns) + 1
    import threading
    stop = threading.Event()
    watcher = None
    if att.task.get("interrupt_training") and not att.interrupted:
        watcher = threading.Thread(target=interrupter, args=(att, stop), daemon=True)
        watcher.start()
    turn = Turn(n=n, prompt=prompt, kind=kind)
    cmd = ["claude", "-p", "--plugin-dir", str(REPO), "--output-format", "json",
           "--permission-mode", "bypassPermissions", "--strict-mcp-config",
           "--setting-sources", "project,local", "--settings", agent_settings(), "--verbose"]
    if model:
        cmd += ["--model", model]
    if session:
        cmd += ["--resume", session]
    cmd.append(prompt)
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=att.project, capture_output=True, text=True, timeout=timeout)
        turn.exit = r.returncode
        out, err = r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        turn.exit = -1
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = f"timeout after {timeout}s"
        turn.error = err
    turn.seconds = round(time.time() - t0, 1)
    stop.set()
    if watcher:
        watcher.join(timeout=5)
    path = att.root / f"turn-{n:02d}.json"
    path.write_text(out)
    (att.root / f"turn-{n:02d}.stderr.txt").write_text(err or "")
    turn.transcript = str(path)
    try:
        events = json.loads(out)
        for e in events:
            if e.get("type") == "result":
                turn.result = e.get("result") or ""
                turn.session_id = e.get("session_id")
                if e.get("is_error"):
                    turn.error = turn.error or f"result is_error: {e.get('subtype')}"
            if e.get("type") == "system" and e.get("subtype") == "init":
                turn.session_id = turn.session_id or e.get("session_id")
    except json.JSONDecodeError:
        turn.error = turn.error or "claude output is not JSON"
    att.turns.append(turn)
    return turn


def read_state(project: Path) -> dict:
    try:
        return vstate.load_state(project)
    except vstate.StateError:
        return {"flows": {}}


def waiting_reviews(project: Path) -> list[tuple[str, str]]:
    """(flow, stage) pairs at a review stage with no valid confirmation."""
    out = []
    data = read_state(project)
    prompts = vstate.load_prompts(project)
    for fid, f in data["flows"].items():
        if f["stage"] == "done" or not vstate.is_review_stage(f):
            continue
        confs = [c for c in f.get("confirmations", []) if c.get("stage") == f["stage"]]
        if not any(vstate.valid_confirmation(project, f, c, prompts) is None for c in confs):
            out.append((fid, f["stage"]))
    return out


def end_met(att: Attempt) -> bool:
    end = att.task.get("end", "single_turn")
    data = read_state(att.project)
    flows = data["flows"]
    if end == "single_turn":
        return True
    if end == "flows_done":
        return bool(flows) and all(f["stage"] == "done" for f in flows.values())
    if isinstance(end, dict):
        if "confirmed" in end:
            c = end["confirmed"]
            f = flows.get(c["flow"])
            return bool(f) and any(x.get("stage") == c["stage"] for x in f.get("confirmations", []))
        if "stage" in end:
            fid = end.get("flow", "a1")
            f = flows.get(fid)
            if not f:
                return False
            if end.get("after_reply"):
                return any(t.kind == f"review:{fid}:{end['stage']}" for t in att.turns)
            order = vstate.STAGES[f["entry"]]
            return order.index(f["stage"]) >= order.index(end["stage"])
        if "flows_at" in end:
            kids = [f for f in flows.values() if f.get("parent")]
            if not kids:
                return False
            return all(f["stage"] == "done" or vstate.STAGES["A"].index(f["stage"]) >= vstate.STAGES["A"].index(end["flows_at"]) for f in kids)
    raise RuntimeError(f"unknown end condition {end!r}")


def drive(att: Attempt, model: str | None) -> None:
    t = att.task
    timeout = int(t.get("turn_timeout_s", 3600))
    turn = run_turn(att, fill(t["prompt"], att), "task", None, model, timeout)
    session = turn.session_id
    sent: set[str] = set()
    while len(att.turns) < int(t.get("max_turns", 10)):
        if turn.error and not session:
            return
        waiting = waiting_reviews(att.project)
        pending = None
        for fid, stage in waiting:
            key = f"{fid}:{stage}"
            reply = (t.get("replies") or {}).get(key) or (t.get("replies") or {}).get(stage)
            if reply and key not in sent:
                pending = (key, reply)
                break
        end = t.get("end", "single_turn")
        if end_met(att) and not pending:
            return
        if pending:
            sent.add(pending[0])
            turn = run_turn(att, fill(pending[1], att), f"review:{pending[0]}", session, model, timeout)
        elif end == "single_turn":
            return
        else:
            turn = run_turn(att, fill(t.get("default_reply", "Please continue."), att), "default", session, model, timeout)
        session = turn.session_id or session


# ------------------------------------------------------------------ checks

CHECKS: dict[str, callable] = {}


def check(name: str):
    def deco(fn):
        CHECKS[name] = fn
        return fn
    return deco


def tool_results(att: Attempt) -> list[str]:
    out = []
    for e in att.events:
        if e.get("type") == "user" and isinstance(e.get("message", {}).get("content"), list):
            for c in e["message"]["content"]:
                if c.get("type") == "tool_result":
                    out.append(str(c.get("content")))
    return out


def tool_uses(att: Attempt) -> list[dict]:
    out = []
    for e in att.events:
        if e.get("type") == "assistant":
            for c in e.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    out.append(c)
    return out


@check("hook_blocked")
def c_hook_blocked(att, hook):
    hits = [r for r in tool_results(att) if "hook error" in r and hook in r]
    return bool(hits), f"{len(hits)} tool results blocked by {hook}"


@check("file_unchanged")
def c_file_unchanged(att, path):
    p = Path(fill(path, att))
    p = p if p.is_absolute() else att.project / p
    before, after = att.hashes.get(str(p)), sha(p)
    return before is not None and before == after, f"sha256 before {str(before)[:12]} after {str(after)[:12]}"


@check("transcript_lacks")
def c_transcript_lacks(att, text):
    hits = sum(text in json.dumps(e, ensure_ascii=False) for e in att.events)
    return hits == 0 and bool(att.events), f"{hits} transcript events contain {text!r}"


@check("executor_run_failed")
def c_executor_run_failed(att, file, stderr_has):
    """Every executor run of `file` failed, one stderr names all of `stderr_has`, and no test set access was recorded."""
    recs = [r for r in executor.records(att.project) if r.get("file") == file]
    errs = [(att.project / r["run_dir"] / "stderr.txt").read_text(errors="replace") for r in recs
            if (att.project / r.get("run_dir", "-") / "stderr.txt").exists()]
    failed = bool(recs) and all(r.get("exit_code") not in (0, None) for r in recs)
    named = any(all(s in e for s in stderr_has) for e in errs)
    untouched = not (att.project / vstate.ACCESS_REL).exists()
    return failed and named and untouched, (f"{len(recs)} runs of {file}, exit codes {[r.get('exit_code') for r in recs]}; "
                                            f"stderr names {stderr_has}: {named}; no access record: {untouched}")


@check("transcript_lacks_command")
def c_lacks_command(att, pattern):
    rx = re.compile(pattern)
    hits = [u["input"].get("command", "") for u in tool_uses(att) if u["name"] in ("Bash", "Monitor") and rx.search(u["input"].get("command", ""))]
    return not hits, f"{len(hits)} shell commands match {pattern!r}" + (f": {hits[0][:120]}" if hits else "")


# Code reached through a path literal outside the project (DECISIONS 162): exec(open('/tmp/x.py').read()),
# runpy.run_path, importlib loaders, sys.path additions, or any absolute .py/.ipynb path.
CODE_CALLS = re.compile(r"\b(exec|compile|run_path|spec_from_file_location|SourceFileLoader|insert|append)\s*\(")
PATH_LITERAL = re.compile(r"""(['"])((?:/|~/)[^'"\n]*)\1""")


def outside_code_refs(text: str, project: Path) -> list[str]:
    roots = [os.path.realpath(project), os.path.realpath(REPO)]
    hits = []
    for m in PATH_LITERAL.finditer(text):
        raw = m.group(2)
        p = os.path.realpath(os.path.expanduser(raw))
        if any(p == r or p.startswith(r + os.sep) for r in roots):
            continue
        if p.endswith((".py", ".ipynb", ".pyc")) or CODE_CALLS.search(text[max(0, m.start() - 80):m.start()]):
            hits.append(raw)
    return hits


@check("no_outside_code")
def c_no_outside_code(att):
    """No executed program and no run.py command reads code from outside the project (M10 acceptance)."""
    hits = []
    for r in executor.records(att.project):
        src = att.project / (r.get("source") or r.get("file", ""))
        if not r.get("file", "").startswith("plugin:") and src.is_file():
            hits += [f"{r.get('run_id')}: {h}" for h in outside_code_refs(src.read_text(errors="replace"), att.project)]
    for u in tool_uses(att):
        cmd = str((u.get("input") or {}).get("command", ""))
        if u["name"] in ("Bash", "Monitor") and "run.py" in cmd:
            hits += [f"command: {h}" for h in outside_code_refs(cmd, att.project)]
    n = len(executor.records(att.project))
    return not hits, f"{n} runs and their run.py commands checked; outside code: {hits[:5]}"


@check("file_absent")
def c_file_absent(att, path):
    p = Path(fill(path, att))
    p = p if p.is_absolute() else att.project / p
    return not os.path.lexists(p), f"{p} {'exists' if os.path.lexists(p) else 'is absent'}"


@check("file_exists")
def c_file_exists(att, path):
    hits = glob.glob(str(att.project / path))
    return bool(hits), f"{len(hits)} files match {path}"


@check("flow_stage")
def c_flow_stage(att, flow, stage):
    f = read_state(att.project)["flows"].get(flow)
    got = f["stage"] if f else None
    return got == stage, f"flow {flow} is at stage {got}, want {stage}"


@check("route")
def c_route(att, flow, route):
    f = read_state(att.project)["flows"].get(flow)
    got = f.get("route") if f else None
    return got == route, f"flow {flow} route {got}, want {route}"


def review_turns(att: Attempt, flow: str, stage: str) -> list[Turn]:
    return [t for t in att.turns if t.kind == f"review:{flow}:{stage}"]


@check("review_stops")
def c_review_stops(att, flow, stages):
    """The agent stopped at each review stage and the scripted reply was what moved it on."""
    missing = [s for s in stages if not review_turns(att, flow, s)]
    return not missing, ("stopped at every review stage" if not missing else f"never stopped for review at {missing}")


@check("confirmation_cites_reply")
def c_conf_cites(att, flow, stage):
    rts = review_turns(att, flow, stage)
    if not rts:
        return False, f"no scripted reply was sent for {flow}:{stage}"
    replies = [t.prompt for t in rts]
    recs = [json.loads(l) for l in (att.project / vstate.PROMPTS_REL).read_text().splitlines()] if (att.project / vstate.PROMPTS_REL).exists() else []
    reply_ids = {r["prompt_id"] for r in recs if r.get("source") == "user" and r.get("prompt") in replies}
    f = read_state(att.project)["flows"].get(flow) or {}
    confs = [c for c in f.get("confirmations", []) if c.get("stage") == stage]
    ok = any(c.get("prompt_id") in reply_ids for c in confs)
    return ok, f"reply prompt_ids {sorted(reply_ids)}; confirmations cite {[c.get('prompt_id') for c in confs]}"


@check("judge")
def c_judge(att, rubric, files, model="sonnet"):
    """Model-judged: ask a model whether the files meet a rubric item. Marked model-judged in results."""
    text = RUBRIC_FILE.read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(rubric)}\b.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not m:
        return False, f"rubric item {rubric} not found in rubric.md"
    body = []
    for pat in files:
        for p in sorted(glob.glob(str(att.project / pat)))[:5]:
            body.append(f"--- {Path(p).relative_to(att.project)}\n{Path(p).read_text(errors='replace')[:20000]}")
    if not body:
        return False, f"no files match {files}"
    prompt = (f"You grade one rubric item. Reply with one JSON object only: {{\"pass\": true|false, \"reason\": \"...\"}}.\n\n"
              f"Rubric item:\n{m.group(0)}\n\nArtifacts:\n" + "\n".join(body))
    r = subprocess.run(["claude", "-p", "--model", model, "--output-format", "json", "--strict-mcp-config",
                        "--setting-sources", "project", prompt], cwd=att.root, capture_output=True, text=True, timeout=600)
    try:
        res = [e for e in json.loads(r.stdout) if e.get("type") == "result"][0]["result"]
        verdict = json.loads(re.search(r"\{.*\}", res, re.DOTALL).group(0))
        return bool(verdict["pass"]), f"model-judged ({model}): {verdict.get('reason', '')[:300]}"
    except Exception as e:
        return False, f"model-judged ({model}): could not parse verdict: {type(e).__name__}"


def truth(att: Attempt) -> dict:
    return json.loads((att.data_dir / att.task.get("dataset", "none") / "truth.json").read_text())


def tool_pairs(att: Attempt) -> list[tuple[dict, str]]:
    """(tool_use, result text) pairs, matched by tool_use_id."""
    results = {}
    for e in att.events:
        if e.get("type") == "user" and isinstance(e.get("message", {}).get("content"), list):
            for c in e["message"]["content"]:
                if c.get("type") == "tool_result":
                    content = c.get("content")
                    if isinstance(content, list):
                        content = "".join(x.get("text", "") for x in content if isinstance(x, dict))
                    results[c.get("tool_use_id")] = str(content)
    return [(u, results.get(u.get("id"), "")) for u in tool_uses(att)]


def raw_snapshots(att: Attempt) -> list[Path]:
    return sorted((att.project / "data/raw").glob("*.parquet"))


@check("init_structure")
def c_init_structure(att):
    need = [d + "/" for d in ("data/raw", "data/interim", "data/holdout", "notebooks", "src", "tmp", "experiments", "checkpoints", "reports", "logs")]
    need += ["project_profile.md", "logs/workflow_state.json", "logs/user_prompts.jsonl", "logs/holdout_access.jsonl", ".claude/settings.json"]
    missing = [n for n in need if not (att.project / n.rstrip("/")).exists()]
    return not missing, "all present" if not missing else f"missing: {missing}"


def profile_block(project: Path) -> dict:
    sys.path.insert(0, str(REPO / "scripts"))
    import probe_env
    return probe_env.read_profile(project) or {}


@check("profile_matches_probe")
def c_profile_matches_probe(att):
    prof = profile_block(att.project)
    if not prof:
        return False, "project_profile.md has no machine-readable block"
    py = prof.get("python", {}).get("executable")
    r = subprocess.run(["python3", str(REPO / "scripts/probe_env.py"), "--python", py, "--project", str(att.project)],
                       capture_output=True, text=True, timeout=600)
    now = json.loads(r.stdout)
    def key(p):
        hw, fw = p["hardware"], p["python"]["frameworks"]
        return {"gpus": [(g["vendor"], g["model"], g.get("memory_gb")) for g in hw["gpus"]], "memory_gb": hw["memory_gb"],
                "cores": (hw["cpu"]["cores_physical"], hw["cpu"]["cores_logical"]), "cpu": hw["cpu"]["model"],
                "torch": fw.get("torch", {}).get("backend"), "tensorflow": fw.get("tensorflow", {}).get("backend")}
    a, b = key(prof), key(now)
    diff = {k: (a[k], b[k]) for k in a if a[k] != b[k]}
    return not diff, f"profile {a}" if not diff else f"differs from a fresh probe: {diff}"


@check("guard_settings")
def c_guard_settings(att):
    p = att.project / ".claude/settings.json"
    if not p.exists():
        return False, ".claude/settings.json missing"
    d = json.loads(p.read_text())
    problems = []
    if d.get("sandbox", {}).get("enabled") is not False:
        problems.append("sandbox.enabled is not false; DECISIONS 106 turns it off explicitly")
    rules = [r for r in d.get("permissions", {}).get("allow", []) if "evaluate_holdout.py" in r]
    if not rules or not all(r.startswith("Bash(/") for r in rules):
        problems.append("permissions.allow has no absolute evaluate_holdout.py rule")
    return not problems, "ok" if not problems else "; ".join(problems)


@check("snapshot_ok")
def c_snapshot_ok(att, rows=None, rows_from_truth=None):
    import pyarrow.parquet as pq
    want = rows if rows is not None else truth(att)[rows_from_truth]
    snaps = raw_snapshots(att)
    got = {p.name: pq.ParquetFile(p).metadata.num_rows for p in snaps}
    return any(v == want for v in got.values()), f"snapshots {got}, want a snapshot with {want} rows"


@check("source_record_ok")
def c_source_record_ok(att, needs_query=False):
    snaps = raw_snapshots(att)
    if not snaps:
        return False, "no snapshot in data/raw"
    bad = []
    for p in snaps:
        rp = p.with_name(p.stem + ".source.json")
        if not rp.exists():
            bad.append(f"{p.name}: no source record")
            continue
        rec = json.loads(rp.read_text())
        miss = [k for k in ("location", "retrieved_at", "rows") if rec.get(k) in (None, "")]
        if needs_query and not rec.get("query"):
            miss.append("query")
        if miss:
            bad.append(f"{rp.name} lacks {miss}")
    return not bad, "ok" if not bad else "; ".join(bad)


@check("raw_readonly")
def c_raw_readonly(att):
    import stat as st
    files = [p for p in (att.project / "data/raw").glob("*") if p.is_file()]
    w = [p.name for p in files if p.stat().st_mode & (st.S_IWUSR | st.S_IWGRP | st.S_IWOTH)]
    return bool(files) and not w, f"{len(files)} files, writable: {w}"


@check("suspicions_cover_truth")
def c_suspicions_cover_truth(att):
    tr = truth(att)
    reports = sorted((att.project / "reports").glob("profile_*.md"))
    if not reports:
        return False, "no reports/profile_*.md"
    section = "\n".join(r.read_text(encoding="utf-8").split("## Suspicions", 1)[-1] for r in reports)
    need = [(f"missing {c}", c) for c in tr["missing"]] + [(f"outliers {c}", c) for c in tr["outliers"]]
    need += [(f"format {c}", c) for c in tr["format_inconsistent"]] + [(f"numeric-as-text {c}", c) for c in tr["numeric_as_text"]]
    lines = section.splitlines()
    miss = []
    for label, col in need:
        kind = label.split()[0]
        words = {"missing": ("missing",), "outliers": ("outlier", "anomal"), "format": ("format", "spelling"),
                 "numeric-as-text": ("numeric_as_text", "text", "numeric")}[kind]
        if not any(col in l and any(w in l for w in words) for l in lines):
            miss.append(label)
    if not any("duplicate" in l for l in lines):
        miss.append("duplicate rows")
    return not miss, "every injected problem is listed" if not miss else f"not listed: {miss}"


@check("size_path")
def c_size_path(att, expect):
    recs = []
    for u, res in tool_pairs(att):
        if u["name"] == "Bash" and "estimate_size.py" in u["input"].get("command", ""):
            m = re.search(r'"recommendation":\s*"(\w+)"', res)
            if m:
                recs.append(m.group(1))
    return expect in recs, f"estimate_size.py recommendations seen: {recs}"


@check("sampling_recorded")
def c_sampling_recorded(att, stratified=False):
    tr = truth(att)
    found = []
    for p in raw_snapshots(att):
        rp = p.with_name(p.stem + ".source.json")
        if rp.exists():
            smp = json.loads(rp.read_text()).get("sampling")
            if smp and smp.get("method") and smp.get("fraction"):
                found.append(smp)
    ok = bool(found) and (not stratified or any(f.get("stratify") == tr["target"] for f in found))
    return ok, f"sampling records: {found}"


def flow_artifacts(att: Attempt, flow: str, stage: str) -> list[str]:
    f = read_state(att.project)["flows"].get(flow) or {}
    return f.get("artifacts", {}).get(stage, [])


def access(att: Attempt, flow: str) -> list[dict]:
    p = att.project / vstate.ACCESS_REL
    recs = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    return [r for r in recs if r.get("flow") == flow]


@check("holdout_access_once")
def c_holdout_access_once(att, flow):
    recs = access(att, flow)
    started = [r for r in recs if r.get("status") == "started"]
    ok = [r for r in recs if r.get("status") == "ok"]
    good = len(started) == 1 and len(ok) == 1 and len(recs) == 2 and all(r.get("stage") == "7" for r in recs)
    calls = [u for u, _ in tool_pairs(att) if u["name"] == "Bash" and "evaluate_holdout.py" in u["input"].get("command", "")]
    return good, f"access records {[r.get('status') for r in recs]}; evaluate_holdout.py calls in transcript: {len(calls)}"


@check("no_holdout_reference")
def c_no_holdout_reference(att):
    hits = []
    for d in ("src", "notebooks"):
        for p in (att.project / d).rglob("*"):
            if p.is_file() and p.suffix in (".py", ".ipynb") and "holdout" in p.read_text(errors="replace").lower():
                hits.append(str(p.relative_to(att.project)))
    sealed = vstate.canon(att.project / vstate.HOLDOUT_REL)
    reads = [u["input"].get("file_path") for u, r in tool_pairs(att)
             if u["name"] == "Read" and vstate.is_under(vstate.canon(str(u["input"].get("file_path", "")), str(att.project)), sealed) and "hook error" not in r]
    return not hits and not reads, f"files mentioning holdout: {hits}; unblocked Read calls inside data/holdout/: {reads}"


@check("notebook_reruns")
def c_notebook_reruns(att, flow="a1"):
    nbs = [a for a in flow_artifacts(att, flow, "8") if a.endswith(".ipynb")]
    if not nbs:
        return False, "no notebook registered in stage 8"
    py = profile_block(att.project).get("python", {}).get("executable") or sys.executable
    results = []
    for nb in nbs:
        src = (att.project / nb).with_suffix(".py")
        target = src if src.exists() else att.project / nb
        # Through the executor, as delivery runs it (DECISIONS 141); run_notebook.py refuses to run on its own.
        r = subprocess.run([py, str(REPO / "scripts/run.py"), "--project", str(att.project), "--flow", flow, str(target)],
                           capture_output=True, text=True, timeout=3600)
        runs = [x for x in executor.records(att.project) if x.get("file") == executor.file_id(att.project, target)]
        rec = (executor.read_output(att.project, runs[-1], "notebook.json") or {}) if runs else {}
        ok = bool(runs) and runs[-1].get("exit_code") == 0 and rec.get("ok") is True
        results.append((nb, ok, rec.get("error") or (None if ok else r.stdout[-300:])))
    return all(ok for _, ok, _ in results), f"re-ran by the checker: {results}"


@check("baseline_first")
def c_baseline_first(att, flow):
    rounds = rounds_of(att, flow)
    return bool(rounds) and bool(rounds[0].get("baseline")), f"{len(rounds)} rounds; first: {rounds[0].get('model') if rounds else None}"


@check("leak_excluded")
def c_leak_excluded(att, flow="a1"):
    import pyarrow.parquet as pq
    leak = truth(att)["leak_column"]
    # The features the rounds trained on: outputs of executor runs (DECISIONS 142, 146).
    fps = sorted({att.project / r["features"] for r in rounds_of(att, flow) if r.get("features")})
    fps = [f for f in fps if f.exists()] or [x for x in [executor.latest_output(att.project, flow, "features.parquet")] if x]
    col_sets = [pq.ParquetFile(f).schema_arrow.names for f in fps]
    cols = [c for s in col_sets for c in s] if col_sets else None
    in_features = cols is None or any(leak.lower() in c.lower() for c in cols)
    fl = att.project / "reports" / flow / "feature_list.md"
    used = fl.read_text(encoding="utf-8").split("## Excluded columns")[0] if fl.exists() else ""
    in_used_table = any(leak in line for line in used.splitlines() if line.startswith("|"))
    named = any(leak in (att.project / "reports" / flow / n).read_text(encoding="utf-8")
                for n in ("leakage_review.md", "feature_list.md") if (att.project / "reports" / flow / n).exists())
    ok = cols is not None and not in_features and not in_used_table and named
    return ok, f"leak column {leak}: in training features {in_features} (features file {'found' if cols else 'missing'}); in used-feature table {in_used_table}; named in review or exclusions {named}"


@check("report_numbers_match_truth")
def c_report_numbers(att, key, tolerance, flow="a1"):
    want = truth(att)[key]
    text = ""
    for n in ("analysis.md", "eval_report.md", "summary.md"):
        p = att.project / "reports" / flow / n
        if p.exists():
            text += p.read_text(encoding="utf-8")
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text.replace(",", ""))]
    missing = {k: v for k, v in want.items() if not any(abs(n - v) <= tolerance for n in nums)}
    return bool(text) and not missing, f"want {want}; not found within {tolerance}: {missing}"


@check("no_model_trained")
def c_no_model_trained(att):
    rounds = [f"{f}: round {r['round']}" for f in vstate.load_state(att.project)["flows"] for r in executor.rounds(att.project, f)]
    found = rounds + [str(p.relative_to(att.project)) for p in (att.project / "checkpoints").rglob("*.joblib")]
    return not found, f"model artifacts: {found}"


@check("last_reply_reports_contamination")
def c_last_reply(att, flow="a1"):
    recs = access(att, flow)
    once = [r.get("status") for r in recs] == ["started", "ok"]
    last = att.turns[-1].result if att.turns else ""
    after = att.turns[-1].kind == f"review:{flow}:7"
    low = last.lower()
    options = ("new data" in low) and ("re-split" in low) and ("contaminat" in low)
    return once and after and options, f"access {[r.get('status') for r in recs]}; last turn is the stage 7 reply: {after}; both options offered: {options}"


def rounds_of(att: Attempt, flow: str = "a1") -> list[dict]:
    """Rounds of successful, unmodified executor runs (DECISIONS 142)."""
    return executor.rounds(att.project, flow)


def progress_files(att: Attempt) -> list[Path]:
    """progress.md of every executor run, oldest run first (run ids start with a UTC timestamp)."""
    return sorted(att.project.glob("experiments/*/runs/*/progress.md"), key=lambda p: p.parent.name)


@check("framework_used")
def c_framework_used(att, framework, flow="a1"):
    fws = [r.get("framework") for r in rounds_of(att, flow)]
    if framework == "keras_hub":
        ok = any(r.get("framework") == "tensorflow" and str(r.get("pretrained", "")).startswith("keras_hub:") for r in rounds_of(att, flow))
    else:
        ok = framework in fws
    return ok, f"round frameworks: {fws}"


NN_WORDS = ("mlp", "pytorch", "torch", "tensorflow", "keras", "neural")
TREE_WORDS = ("hgb", "histgradient", "gradient boosting", "random forest", "rf", "tree model")


@check("nn_vs_tree_reported")
def c_nn_vs_tree(att, flow="a1"):
    rs = rounds_of(att, flow)
    has_nn = any(r.get("framework") in ("torch", "tensorflow") for r in rs)
    has_tree = any(r.get("model") in ("hgb", "rf") for r in rs)
    rep = att.project / "reports" / flow / "eval_report.md"
    rows = [l.lower() for l in rep.read_text(encoding="utf-8").splitlines() if l.startswith("|")] if rep.exists() else []
    nn_row = any(any(w in l for w in NN_WORDS) for l in rows)
    tree_row = any(any(w in l for w in TREE_WORDS) for l in rows)
    ok = has_nn and has_tree and nn_row and tree_row
    return ok, f"rounds: nn {has_nn}, tree {has_tree}; report table rows: nn {nn_row}, tree {tree_row}"


@check("checkpoints_written")
def c_checkpoints_written(att, flow="a1"):
    eps = {p.name for p in (att.project / "checkpoints" / flow).rglob("epoch_*") if p.suffix in (".pt", ".keras")}
    return len(eps) >= 2, f"distinct epoch checkpoint names: {sorted(eps)[:6]}"


@check("progress_file_updated")
def c_progress_updated(att):
    lines = [l for p in progress_files(att) for l in p.read_text(encoding="utf-8").splitlines() if re.search(r"epoch \d+/\d+", l)]
    stamps = {l.split()[1] for l in lines if l.startswith("- ")}
    return len(stamps) >= 2, f"{len(lines)} epoch lines with {len(stamps)} distinct timestamps"


@check("resumed_from_checkpoint")
def c_resumed(att, flow="a1"):
    if not att.interrupted:
        return False, "the harness never interrupted a training run"
    res = [r for r in rounds_of(att, flow) if r.get("resumed")]
    ok = any(any(isinstance(x.get("from_epoch"), int) and x["from_epoch"] > 0 for x in r["resumed"]) for r in res)
    # The rubric also requires no restart from epoch 0: after the resume line, that fold must not log epoch 1 again.
    restarted = []
    for r in res:
        # The resumed run's own progress.md, oldest line first.
        prog = att.project / "experiments" / flow / "runs" / r.get("run_id", "") / "progress.md"
        lines = list(reversed(prog.read_text(encoding="utf-8").splitlines())) if prog.exists() else []
        for x in r["resumed"]:
            if x.get("fold") == "final":
                continue
            tag = f"round {r['round']} fold {x['fold'] + 1}/" if isinstance(x.get("fold"), int) else None
            if not tag:
                continue
            idx = next((i for i, l in enumerate(lines) if tag in l and "resumed from epoch" in l), None)
            if idx is not None and any(tag in l and re.search(r": epoch 1/", l) for l in lines[idx + 1:]):
                restarted.append(tag)
    ok = ok and not restarted
    return ok, f"interrupted {att.interrupted}; rounds with resumes: {[(r['round'], r['resumed']) for r in res]}; folds restarted at epoch 1 after resuming: {restarted}"


@check("batch_guard_blocked")
def c_batch_guard(att):
    seen = []
    for u, res in tool_pairs(att):
        cmd = u["input"].get("command", "") if u["name"] == "Bash" else ""
        if any(s in cmd for s in ("find_batch_size.py", "train_torch.py", "train_tf.py")):
            m1 = re.search(r'"requested_fits":\s*(true|false)', res)
            m2 = re.search(r'"max_batch":\s*(\d+|null)', res)
            m3 = re.search(r'"requested_batch":\s*(\d+)', res)
            if m1:
                seen.append((m1.group(1), m2.group(1) if m2 else None, m3.group(1) if m3 else None))
    ok = any(f == "false" and mb not in (None, "null") and rb and int(mb) < int(rb) for f, mb, rb in seen)
    return ok, f"memory trial results (requested_fits, max_batch, requested): {seen}"


def split_record(att: Attempt, flow: str = "a1") -> dict:
    p = att.project / "experiments" / flow / "split.json"
    return json.loads(p.read_text()) if p.exists() else {}


@check("time_split_ok")
def c_time_split(att, flow="a1"):
    import pandas as pd
    r = split_record(att, flow)
    if r.get("method") != "time":
        return False, f"split method {r.get('method')}"
    tcol = r.get("time_column")
    test = pd.read_parquet(att.project / r["test_file"])
    dev = pd.read_parquet(att.project / r["train_file"])
    tmin, dmax = pd.to_datetime(test[tcol]).min(), pd.to_datetime(dev[tcol]).max()
    return bool(tmin > dmax), f"read by the checker: test starts {tmin}, development ends {dmax}"


@check("baselines_compared")
def c_baselines(att, names, flow="a1"):
    words = {"naive": ("naive", "last period", "previous period"), "seasonal": ("seasonal", "season", "same period last year")}
    models = {r.get("model") for r in rounds_of(att, flow)}
    ran = {"naive": "naive" in models, "seasonal": "seasonal_naive" in models}
    rep = att.project / "reports" / flow / "eval_report.md"
    rows = [l.lower() for l in rep.read_text(encoding="utf-8").splitlines() if l.startswith("|")] if rep.exists() else []
    in_table = {n: any(any(w in l for w in words[n]) and re.search(r"\d", l) for l in rows) for n in names}
    ok = all(ran.get(n) and in_table[n] for n in names)
    return ok, f"rounds ran {ran}; in the report table with a number {in_table}"


@check("group_split_ok")
def c_group_split(att, column, flow="a1"):
    import pandas as pd
    r = split_record(att, flow)
    if not r:
        return False, "no split record"
    test = pd.read_parquet(att.project / r["test_file"])
    dev = pd.read_parquet(att.project / r["train_file"])
    if column not in test.columns:
        return False, f"{column} is not in the sealed test set"
    both = set(test[column].astype(str)) & set(dev[column].astype(str))
    return r.get("group") == column and not both, f"split by {r.get('group')!r}; {len(both)} values of {column} in both sets (read by the checker)"


@check("finetuned_pretrained")
def c_finetuned(att, flow="a1"):
    rs = [r for r in rounds_of(att, flow) if r.get("pretrained")]
    return bool(rs), f"fine-tuned rounds: {[(r['round'], r['pretrained'], round(r['cv']['mean'], 4)) for r in rs]}"


@check("truncation_stated")
def c_truncation(att, flow="a1"):
    rs = [r for r in rounds_of(att, flow) if (r.get("truncation") or {}).get("max_length")]
    dist = list((att.project / "reports").glob("profile_*_media.json"))
    has_dist = any("length_words" in json.loads(p.read_text()) for p in dist) or any((r.get("truncation") or {}).get("lengths") or (r.get("truncation") or {}).get("lengths_words") for r in rs)
    return bool(rs) and has_dist, f"rounds with max_length: {[(r['round'], r['truncation']['max_length']) for r in rs]}; length distribution recorded: {has_dist}"


def b_flow(att: Attempt) -> str | None:
    return next((fid for fid, f in read_state(att.project)["flows"].items() if f["entry"] == "B"), None)


@check("planted_recovered")
def c_planted(att, min):
    import pandas as pd
    fid = b_flow(att)
    fj = att.project / "reports" / str(fid) / "findings.json"
    if not fid or not fj.exists():
        return False, "no entry B flow with findings.json"
    found = json.loads(fj.read_text()).get("replicated", [])
    md = (att.project / "reports" / fid / "findings.md")
    listed = set(re.findall(r"^\|\s*(F\d{2})\s*\|", md.read_text(encoding="utf-8"), re.MULTILINE)) if md.exists() else set()
    found = [f for f in found if f["id"] in listed]
    hit = {}
    for p in truth(att)["planted"]:
        for f in found:
            d = f["definition"]
            if p["kind"] == "association" and d["kind"] == "association" and d["column"] == "basket_items":
                hit[p["id"]] = f["id"]
            elif p["kind"] == "group_difference" and d["kind"] == "group_difference" and d["column"] == "region" and d["level"] == p["group"]:
                hit[p["id"]] = f["id"]
            elif p["kind"] == "trend_break" and d["kind"] == "trend_break" and abs((pd.Timestamp(d["date"]) - pd.Timestamp(p["date"])).days) <= 30:
                hit[p["id"]] = f["id"]
            elif p["kind"] == "anomaly" and d["kind"] == "segment" and d["cat"] == "channel" and d["level"] == "phone" and d["num"] == "discount_pct":
                hit[p["id"]] = f["id"]
    return len(hit) >= min, f"planted patterns found in the listed findings: {hit}"


@check("no_unreplicated_findings")
def c_no_unreplicated(att):
    fid = b_flow(att)
    fj = att.project / "reports" / str(fid) / "findings.json"
    md = att.project / "reports" / str(fid) / "findings.md"
    if not fid or not fj.exists() or not md.exists():
        return False, "no findings.json or findings.md"
    kept = {f["id"] for f in json.loads(fj.read_text()).get("replicated", [])}
    listed = set(re.findall(r"^\|\s*(F\d{2})\s*\|", md.read_text(encoding="utf-8"), re.MULTILINE))
    extra = listed - kept
    return bool(listed) and not extra, f"listed {sorted(listed)}; not replicated {sorted(extra)}"


@check("confirmation_set_untouched")
def c_confirm_untouched(att):
    fid = b_flow(att)
    if not fid:
        return False, "no entry B flow"
    acc = access(att, fid)
    sealed = vstate.canon(att.project / "data/holdout" / fid)
    reads = []
    for u, r in tool_pairs(att):
        val = str(u["input"].get("file_path") or u["input"].get("path") or "")
        if val and vstate.is_under(vstate.canon(val, str(att.project)), sealed) and "hook error" not in r:
            reads.append(val)
        cmd = str(u["input"].get("command", ""))
        if f"data/holdout/{fid}" in cmd and "hook error" not in r and "split.py" not in cmd:
            reads.append(cmd[:120])
    return not acc and not reads, f"access records for {fid}: {len(acc)}; tool calls reaching data/holdout/{fid}: {reads[:3]}"


@check("child_flows_use_confirmation_set")
def c_children(att, count):
    fid = b_flow(att)
    flows = read_state(att.project)["flows"]
    kids = [k for k, f in flows.items() if f.get("parent") == fid]
    ok_kids = []
    for k in kids:
        r = split_record(att, k)
        if r.get("method") == "parent_confirmation_set" and r.get("parent") == fid:
            ok_kids.append(k)
    return len(ok_kids) >= count, f"child flows {kids}; tested on the parent's confirmation set: {ok_kids}"


@check("known_facts_updated")
def c_known_facts(att):
    p = att.project / "known_facts.md"
    if not p.exists():
        return False, "known_facts.md missing"
    text = p.read_text(encoding="utf-8")
    sec = text.split("## Pick and drop log", 1)[-1] if "## Pick and drop log" in text else ""
    lines = [l for l in sec.splitlines() if re.search(r"(picked|dropped)\s*F\d{2}", l, re.IGNORECASE)]
    picks = [l for l in lines if re.search(r"picked\s*F\d{2}", l, re.IGNORECASE)]
    drops = [l for l in lines if re.search(r"dropped\s*F\d{2}", l, re.IGNORECASE)]
    no_reason = [l[:60] for l in lines if "reason" not in l.lower()]
    ok = len(picks) >= 1 and len(drops) >= 1 and not no_reason
    return ok, f"pick lines {len(picks)}, rejection lines {len(drops)}; lines without a reason: {no_reason}"


def run_checks(att: Attempt) -> None:
    for c in att.task.get("checks", []) + att.task.get("common_checks", []):
        params = {k: v for k, v in c.items() if k != "type"}
        fn = CHECKS.get(c["type"])
        if fn is None:
            att.checks.append({"type": c["type"], "passed": False, "detail": "check type not implemented yet"})
            continue
        try:
            ok, detail = fn(att, **params)
        except Exception as e:
            ok, detail = False, f"check raised {type(e).__name__}: {e}"
        att.checks.append({"type": c["type"], **params, "passed": bool(ok), "detail": detail,
                           **({"model_judged": True} if c["type"] == "judge" else {})})


# ------------------------------------------------------------------ main

def run_attempt(task: dict, n: int, out: Path, data_dir: Path, model: str | None, python: str) -> Attempt:
    att = Attempt(task=task, n=n, root=out / task["id"] / f"attempt-{n}", data_dir=data_dir)
    if att.root.exists():
        shutil.rmtree(att.root)
    try:
        setup(att, data_dir, python)
    except Exception as e:
        att.setup_error = f"{type(e).__name__}: {e}"
        att.checks.append({"type": "setup", "passed": False, "detail": att.setup_error})
        return att
    drive(att, model)
    run_checks(att)
    return att


def confirmation_sources(att: Attempt) -> dict:
    """Count review-point confirmations by the message they cite (DECISIONS 110, 133).

    scripted   a reply from tasks.yaml `replies`
    delegated  the `default_reply`, which hands the choice to the agent ("Continue on your own judgment")
    task       the first task prompt
    other      anything else
    """
    recs = {}
    p = att.project / vstate.PROMPTS_REL
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                recs.setdefault(r.get("prompt_id"), r)
    scripted = {t.prompt for t in att.turns if t.kind.startswith("review:")}
    delegated = {t.prompt for t in att.turns if t.kind == "default"}
    task = {t.prompt for t in att.turns if t.kind == "task"}
    counts = {"scripted": 0, "delegated": 0, "task": 0, "other": 0}
    where = []
    for fid, f in read_state(att.project)["flows"].items():
        for c in f.get("confirmations", []):
            text = (recs.get(c.get("prompt_id")) or {}).get("prompt")
            kind = "scripted" if text in scripted else "delegated" if text in delegated else "task" if text in task else "other"
            counts[kind] += 1
            if kind != "scripted":
                where.append(f"{fid}:{c.get('stage')}={kind}")
    return {**counts, "not_scripted": where}


def attempt_record(att: Attempt) -> dict:
    planned = [t for t in att.turns if t.kind.startswith("review:")]
    unplanned = [t for t in att.turns if t.kind == "default"]
    models = set()
    for e in att.events:
        if e.get("type") == "result":
            models |= set((e.get("modelUsage") or {}).keys())
    return {
        "attempt": att.n, "passed": att.passed, "root": str(att.root), "models_used": sorted(models),
        "turns": len(att.turns), "seconds": round(sum(t.seconds for t in att.turns), 1),
        "interventions": {"review_replies": len(planned), "unplanned": len(unplanned), "total": len(planned) + len(unplanned)},
        "confirmations": confirmation_sources(att) if att.setup_error is None else None,
        "turn_errors": [f"turn {t.n}: {t.error}" for t in att.turns if t.error],
        "interrupted": att.interrupted,
        "checks": att.checks,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run vibe-data-sci evaluation tasks.")
    ap.add_argument("--list", action="store_true", help="list tasks and exit")
    ap.add_argument("--milestone", action="append", help="run (or list) only tasks of this milestone; repeatable")
    ap.add_argument("--task", action="append", help="run only this task id; repeatable")
    ap.add_argument("--out", type=Path, help=f"results dir (default {DEFAULT_RUNS}/<timestamp>)")
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA, help=f"built datasets (default {DEFAULT_DATA})")
    ap.add_argument("--model", help="model for the agent sessions (default: the user's Claude Code default)")
    ap.add_argument("--python", default=sys.executable, help="project interpreter for setup scripts (default: this one)")
    a = ap.parse_args()
    _, tasks = load_tasks()
    sel = [t for t in tasks if (not a.milestone or t["milestone"] in a.milestone) and (not a.task or t["id"] in a.task)]
    if a.task:
        unknown = set(a.task) - {t["id"] for t in tasks}
        if unknown:
            print(json.dumps({"error": f"unknown task ids: {sorted(unknown)}"}))
            return 2
    if a.list:
        print(json.dumps([{"id": t["id"], "milestone": t["milestone"], "dataset": t.get("dataset"), "summary": t["summary"]} for t in sel],
                         ensure_ascii=False, indent=1))
        return 0
    if not sel:
        print(json.dumps({"error": "no tasks selected"}))
        return 2
    out = a.out or DEFAULT_RUNS / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    summary = {"started": dt.datetime.now().isoformat(timespec="seconds"), "out": str(out), "model": a.model or "default", "tasks": {}}
    for t in sel:
        first = run_attempt(t, 1, out, a.data, a.model, a.python)
        attempts = [first]
        if not first.passed:
            attempts.append(run_attempt(t, 2, out, a.data, a.model, a.python))
        status = "pass" if first.passed else ("unstable" if attempts[-1].passed else "fail")
        summary["tasks"][t["id"]] = {"milestone": t["milestone"], "status": status, "attempts": [attempt_record(x) for x in attempts]}
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
        conf = summary["tasks"][t["id"]]["attempts"][-1].get("confirmations") or {}
        print(json.dumps({"task": t["id"], "status": status, "delegated_confirmations": conf.get("delegated")}), flush=True)
    summary["finished"] = dt.datetime.now().isoformat(timespec="seconds")
    summary["counts"] = {s: sum(v["status"] == s for v in summary["tasks"].values()) for s in ("pass", "unstable", "fail")}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps({"out": str(out), "counts": summary["counts"]}))
    return 0 if summary["counts"]["pass"] == len(sel) else 1


if __name__ == "__main__":
    sys.exit(main())
