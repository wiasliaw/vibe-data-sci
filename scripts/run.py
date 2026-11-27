#!/usr/bin/env python3
"""The executor: run agent-written code and the plugin's trainers inside an OS sandbox.

The agent writes code; this script runs it (DECISIONS 136). Results count only
when they come from a run recorded here (DECISIONS 142).

  run.py --flow ID [--timeout S] FILE [ARGS...]   run a .py file of the project, a notebook
                                                  under notebooks/, or a plugin trainer
  run.py --flow ID -c "CODE"                      run inline code (saved as code.py in the run dir)
  run.py --flow ID --show                         rounds, status, smoke test and recent runs

Each run gets experiments/<flow>/runs/<run_id>/ (VDS_RUN_DIR). `{run_dir}` in ARGS
is replaced by that path. The child runs with this script's interpreter, in the
project root, inside a sandbox chosen by the flow's stage (DECISIONS 140):

  analyze  stages other than 5 and 6: writes only the run dir (and, for a notebook,
           its paired .ipynb)
  train    stages 5 and 6: also writes checkpoints/<flow>/
  evaluate used by evaluate_holdout.py: writes only its temp dir, no network

No profile can read data/holdout/ or /private/tmp, or write the rest of the
project, the plugin, the interpreter's folders, ~/.claude or /private/tmp
(DECISIONS 149). TMPDIR, MPLCONFIGDIR and IPYTHONDIR point to the run's own
$VDS_RUN_DIR/.tmp, which is not an output and is deleted after the run
(DECISIONS 150); on macOS TMPDIR is a short symlink to it in the user temp dir,
so Unix sockets made there fit in 104 bytes (DECISIONS 160). ~/.cache and ~/.keras are writable for downloads;
/private/var/folders stays writable for the Metal shader cache. Not blocked (DECISIONS 140): local network services and
other system services that can start programs outside the sandbox on purpose.
macOS uses sandbox-exec (tested); Linux uses bubblewrap (NOT verified on real
hardware); without either it refuses.

Before the child starts, the executed file is copied into the run dir
(source/<name>; inline code is code.py) and file_sha256 is the copy's hash; the
sandbox cannot write the copy (DECISIONS 152). After the child exits (signals
are forwarded), one line is appended to logs/runs.jsonl outside the sandbox:
run_id, flow, stage, file, file_sha256, source, args, profile, run_dir,
started_at, ended_at, exit_code, and outputs (every file created or changed in a
writable place, with its sha256; the copy is one of them).

Only the standard library: check_stage.py and the hooks import the readers below.
Exit code: the child's (128+N when it died from signal N); 2 on refusal.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import platform
import secrets
import shutil
import signal
import site
import subprocess
import sys
import threading
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import state  # noqa: E402

RUNS_REL = "logs/runs.jsonl"
NOTEBOOK_RUNNER = "skills/notebook/scripts/run_notebook.py"
SMOKE = "skills/model-training/scripts/smoke_test.py"
TRAINERS = frozenset(f"skills/model-training/scripts/{n}.py" for n in
                     ("train", "train_torch", "train_tf", "finetune_torch", "finetune_tf", "backtest"))
# Plugin scripts that run agent code or produce results: only through this executor (DECISIONS 141).
EXECUTOR_ONLY = TRAINERS | {SMOKE, NOTEBOOK_RUNNER}
TRAIN_STAGES = {"5", "6"}
TMP = "/private/tmp"  # /tmp on macOS; the sandbox can neither read nor write it (DECISIONS 149)


class Refused(Exception):
    pass


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- sandbox

def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def interpreter_dirs() -> list[str]:
    """Folders of the interpreter the child runs with; a writable site-packages would run code outside the sandbox later."""
    dirs = {sys.prefix, sys.base_prefix, sys.exec_prefix, os.path.dirname(os.path.dirname(sys.executable))}
    try:
        dirs |= set(site.getsitepackages()) | {site.getusersitepackages()}
    except AttributeError:
        pass
    return sorted({os.path.realpath(d) for d in dirs} | dirs)


def profile_name(stage: str) -> str:
    return "train" if stage in TRAIN_STAGES else "analyze"


def sandbox_argv(project: Path, writable: list[Path], network: bool, argv: list[str],
                 readonly: list[Path] = ()) -> list[str]:
    """Wrap argv in the OS sandbox: no reads of data/holdout/ or /private/tmp, writes only to `writable`
    (minus `readonly`) and scratch places."""
    proj = os.path.realpath(project)
    home = os.path.realpath(os.path.expanduser("~"))
    scratch = ["/dev", "/private/var/folders", f"{home}/.cache", f"{home}/.keras"]
    unreadable = [proj + "/data/holdout", TMP]
    denied = [proj, os.path.realpath(PLUGIN_ROOT), f"{home}/.claude", *interpreter_dirs()]
    allowed = [os.path.realpath(p) for p in writable]
    for p in [proj, *allowed]:
        if p == TMP or p.startswith(TMP + "/"):
            raise Refused(f"{p} is under /private/tmp, which the sandbox cannot read (DECISIONS 149); "
                          "move the project or set TMPDIR elsewhere")
    if platform.system() == "Darwin" and shutil.which("sandbox-exec"):
        rules = [
            "(version 1)", "(allow default)",
            "(deny file-read* " + " ".join(f"(subpath {_q(p)})" for p in unreadable) + ")",
            "(deny file-write*)",
            "(allow file-write* " + " ".join(f"(subpath {_q(p)})" for p in scratch) + ")",
            "(deny file-write* " + " ".join(f"(subpath {_q(p)})" for p in denied) + ")",
        ]
        if allowed:
            rules.append("(allow file-write* " + " ".join(
                f"({'subpath' if Path(p).is_dir() or not Path(p).suffix else 'literal'} {_q(p)})" for p in allowed) + ")")
        if readonly:
            rules.append("(deny file-write* " + " ".join(f"(subpath {_q(os.path.realpath(p))})" for p in readonly) + ")")
        rules.append('(deny process-exec (literal "/bin/launchctl") (literal "/usr/bin/open") (literal "/usr/bin/osascript"))')
        if not network:
            rules.append("(deny network*)")
        return ["sandbox-exec", "-p", "\n".join(rules)] + argv
    if platform.system() == "Linux" and shutil.which("bwrap"):
        # NOT verified on real hardware.
        cmd = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"]
        for p in (f"{home}/.cache", f"{home}/.keras"):
            if os.path.isdir(p):
                cmd += ["--bind", p, p]
        for p in denied:
            if os.path.exists(p):
                cmd += ["--ro-bind", p, p]
        for p in allowed:
            if os.path.exists(p):
                cmd += ["--bind", p, p]
        for p in readonly:
            cmd += ["--ro-bind", str(p), str(p)]
        cmd += ["--tmpfs", proj + "/data/holdout"]
        if not network:
            cmd.append("--unshare-net")
        return cmd + ["--chdir", proj, "--"] + argv
    raise Refused("no OS sandbox available (macOS sandbox-exec or Linux bwrap); refusing to run agent code")


# ---------------------------------------------------------------- run records (readers)

def records(project: Path) -> list[dict]:
    p = project / RUNS_REL
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


def file_id(project: Path, path: Path) -> str:
    """How a run record names its file: plugin:<rel> for plugin scripts, else project-relative."""
    rp = Path(os.path.realpath(path))
    try:
        return "plugin:" + str(rp.relative_to(os.path.realpath(PLUGIN_ROOT)))
    except ValueError:
        return str(rp.relative_to(os.path.realpath(project)))


def output_ok(project: Path, rec: dict, rel: str) -> bool:
    """The file is a recorded output of rec and still has the recorded content."""
    want = (rec.get("outputs") or {}).get(rel)
    p = project / rel
    return bool(want) and p.is_file() and sha256(p) == want


def successful(project: Path, flow: str | None = None, files: set | frozenset | None = None) -> list[dict]:
    """Records with exit code 0, oldest first, optionally for one flow and a set of file ids."""
    return [r for r in records(project) if r.get("exit_code") == 0 and (flow is None or r.get("flow") == flow)
            and (files is None or r.get("file") in files)]


def run_output(project: Path, rec: dict, name: str) -> Path | None:
    rel = f"{rec.get('run_dir', '')}/{name}"
    return project / rel if output_ok(project, rec, rel) else None


def read_output(project: Path, rec: dict, name: str):
    p = run_output(project, rec, name)
    if p is None:
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def trainer_ids() -> frozenset:
    return frozenset("plugin:" + t for t in TRAINERS)


def rounds(project: Path, flow: str) -> list[dict]:
    """Round records of the flow: round.json of each successful trainer run, in round order, first claim wins."""
    seen: dict[int, dict] = {}
    for rec in successful(project, flow, trainer_ids()):
        r = read_output(project, rec, "round.json")
        if isinstance(r, dict) and isinstance(r.get("round"), int) and r["round"] not in seen:
            seen[r["round"]] = {**r, "run_id": rec["run_id"]}
    return [seen[k] for k in sorted(seen)]


def status(project: Path, flow: str) -> dict:
    """status.json of the latest successful trainer run of the flow, or {}."""
    for rec in reversed(successful(project, flow, trainer_ids())):
        s = read_output(project, rec, "status.json")
        if isinstance(s, dict):
            return {**s, "run_id": rec["run_id"]}
    return {}


def smoke(project: Path, flow: str) -> dict:
    """The latest smoke test run of the flow; a failed or tampered run counts as not passed."""
    runs = [r for r in records(project) if r.get("flow") == flow and r.get("file") == "plugin:" + SMOKE]
    if not runs:
        return {}
    rec = runs[-1]
    s = read_output(project, rec, "smoke.json") if rec.get("exit_code") == 0 else None
    if not isinstance(s, dict):
        return {"ok": False, "run_id": rec.get("run_id"), "exit_code": rec.get("exit_code")}
    return {**s, "run_id": rec["run_id"]}


def produced_by(project: Path, rel: str) -> dict | None:
    """The latest successful run that recorded `rel` as an output, if the file still has that content."""
    rel = str(Path(rel))
    for rec in reversed(successful(project)):
        if rel in (rec.get("outputs") or {}):
            return rec if output_ok(project, rec, rel) else None
    return None


def latest_output(project: Path, flow: str, name: str) -> Path | None:
    """`name` in the run dir of the latest successful run of the flow that wrote it."""
    for rec in reversed(successful(project, flow)):
        if f"{rec.get('run_dir', '')}/{name}" in (rec.get("outputs") or {}):
            return run_output(project, rec, name)
    return None


def require_executor() -> Path:
    """For executor-only scripts: the run dir, or refuse when not started by run.py."""
    d = os.environ.get("VDS_RUN_DIR")
    if not d or not Path(d).is_dir():
        raise Refused("run this script through the executor: <py> scripts/run.py --flow <flow> <script> ... (DECISIONS 141)")
    return Path(d)


# ---------------------------------------------------------------- running

def snapshot(paths: list[Path]) -> dict[str, tuple]:
    out = {}
    for root in paths:
        files = [root] if root.is_file() else ([p for p in root.rglob("*") if p.is_file()] if root.is_dir() else [])
        for p in files:
            st = p.stat()
            out[str(p)] = (st.st_mtime_ns, st.st_size)
    return out


def tee(src, sinks) -> None:
    for chunk in iter(lambda: src.read1(65536) if hasattr(src, "read1") else src.read(65536), b""):
        for s in sinks:
            s.write(chunk)
            s.flush()


def short_tmpdir(tmp: Path, run_id: str) -> Path | None:
    """On macOS, a short symlink to the run's .tmp in the user temp dir, for TMPDIR (DECISIONS 160).

    Unix sockets made under TMPDIR (torch_shm_manager for DataLoader workers, multiprocessing.Manager)
    must fit in 104 bytes; $VDS_RUN_DIR/.tmp of a project under ~/.cache is about 150.
    """
    try:
        base = os.confstr(65537) if platform.system() == "Darwin" else None  # _CS_DARWIN_USER_TEMP_DIR
    except (ValueError, OSError):
        base = None
    if not base:
        return None
    alias = Path(base) / f"vds-{run_id[-6:]}"
    os.symlink(tmp, alias)
    return alias


def append_record(project: Path, rec: dict) -> None:
    p = project / RUNS_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def resolve_file(project: Path, raw: str) -> Path:
    p = Path(os.path.realpath(raw if os.path.isabs(raw) else project / raw))  # relative to the project, like the child's cwd
    plugin = Path(os.path.realpath(PLUGIN_ROOT))
    if p.is_relative_to(plugin):
        rel = str(p.relative_to(plugin))
        if rel not in EXECUTOR_ONLY:
            raise Refused(f"{rel} is a plugin script that runs only plugin code; run it directly, not through the executor")
        return p
    if not p.is_relative_to(os.path.realpath(project)):
        raise Refused(f"{raw} is outside the project; put the code in the project (src/, notebooks/) so the run record can name it")
    if not p.is_file() or p.suffix not in (".py", ".ipynb"):
        raise Refused(f"{raw} is not a .py or .ipynb file")
    return p


def execute(project: Path, flow_id: str, file: str | None, code: str | None, args: list[str], timeout: float | None) -> int:
    flow = state.get_flow(state.load_state(project), flow_id)
    stage = str(flow["stage"])
    run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
    run_rel = f"experiments/{flow_id}/runs/{run_id}"
    run_dir = project / run_rel
    path = run_dir / "code.py" if code is not None else resolve_file(project, file)
    source = path if code is not None else run_dir / "source" / path.name
    tmp = run_dir / ".tmp"
    profile = profile_name(stage)
    dirs = [run_dir] + ([project / "checkpoints" / flow_id] if profile == "train" else [])
    writable = list(dirs)
    args = [a.replace("{run_dir}", str(run_dir)) for a in args]
    notebook = path.suffix in (".py", ".ipynb") and path.is_relative_to(os.path.realpath(project / "notebooks"))
    if notebook:
        writable.append(path.with_suffix(".ipynb"))
        argv = [sys.executable, str(PLUGIN_ROOT / NOTEBOOK_RUNNER), str(path), "--project", str(project)] + args
    else:
        argv = [sys.executable, str(path)] + args
    fid = file_id(project, path)
    cmd = sandbox_argv(project, writable, True, argv, readonly=[source])  # refuses before anything is written
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    before = snapshot(writable)
    # The record names this copy (DECISIONS 152): written before the child starts, and the sandbox cannot write it.
    if code is not None:
        path.write_text(code, encoding="utf-8")
    else:
        source.parent.mkdir()
        shutil.copyfile(path, source)
    file_sha = sha256(source)
    tmp.mkdir()
    alias = short_tmpdir(tmp, run_id)
    env = dict(os.environ, VDS_RUN_DIR=str(run_dir), VDS_RUN_ID=run_id, VDS_FLOW=flow_id, VDS_PROJECT=str(project),
               PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(alias or tmp), MPLCONFIGDIR=str(tmp), IPYTHONDIR=str(tmp))
    started = now()
    print(json.dumps({"run_id": run_id, "run_dir": run_rel, "profile": profile, "file": fid}, ensure_ascii=False), flush=True)
    with open(run_dir / "stdout.txt", "wb") as so, open(run_dir / "stderr.txt", "wb") as se:
        proc = subprocess.Popen(cmd, cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        forward = lambda sig, _frame: proc.poll() is None and proc.send_signal(sig)  # noqa: E731
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, forward)
        threads = [threading.Thread(target=tee, args=(proc.stdout, [so, sys.stdout.buffer]), daemon=True),
                   threading.Thread(target=tee, args=(proc.stderr, [se, sys.stderr.buffer]), daemon=True)]
        for t in threads:
            t.start()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for t in threads:
            t.join(timeout=10)
    shutil.rmtree(tmp, ignore_errors=True)
    if alias is not None and alias.is_symlink():
        alias.unlink()
    after = snapshot(writable + [run_dir])
    outputs = {}
    for p, sig in sorted(after.items()):
        if before.get(p) != sig and not Path(p).is_relative_to(tmp):
            q = Path(p)
            outputs[str(q.relative_to(project))] = sha256(q)
    rec = {"run_id": run_id, "flow": flow_id, "stage": stage, "file": fid, "file_sha256": file_sha,
           "source": str(source.relative_to(project)), "args": args,
           "profile": profile, "run_dir": run_rel, "started_at": started, "ended_at": now(),
           "exit_code": proc.returncode, "outputs": outputs}
    append_record(project, rec)
    print(json.dumps({"run_id": run_id, "exit_code": proc.returncode, "run_dir": run_rel, "outputs": sorted(outputs)},
                     ensure_ascii=False), flush=True)
    rc = proc.returncode
    return 128 - rc if rc < 0 else rc


def show(project: Path, flow_id: str) -> dict:
    state.get_flow(state.load_state(project), flow_id)
    recent = [{k: r.get(k) for k in ("run_id", "stage", "file", "exit_code", "ended_at")}
              for r in records(project) if r.get("flow") == flow_id][-10:]
    return {"flow": flow_id,
            "rounds": [{k: r.get(k) for k in ("round", "model", "change", "run_id")} | {"cv": (r.get("cv") or {}).get("mean")}
                       for r in rounds(project, flow_id)],
            "status": status(project, flow_id), "smoke": {k: v for k, v in smoke(project, flow_id).items() if k != "steps"},
            "recent_runs": recent}


def main() -> int:
    ap = argparse.ArgumentParser(description="Run agent code or a plugin trainer inside the OS sandbox and record the run.")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--project", help="project root (default: nearest project above the cwd)")
    ap.add_argument("--timeout", type=float, help="seconds before the run is stopped (default: none)")
    ap.add_argument("--show", action="store_true", help="print the flow's rounds, status, smoke test and recent runs")
    ap.add_argument("-c", dest="code", help="inline code to run instead of FILE")
    ap.add_argument("file", nargs="?")
    ap.add_argument("args", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    try:
        project = Path(a.project).resolve() if a.project else state.find_project()
        if project is None:
            raise Refused("no vibe-data-sci project here")
        if a.show:
            print(json.dumps(show(project, a.flow), ensure_ascii=False, indent=1))
            return 0
        if (a.code is None) == (a.file is None):
            raise Refused("give exactly one of FILE or -c CODE")
        return execute(project, a.flow, a.file, a.code, a.args, a.timeout)
    except (Refused, state.StateError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
