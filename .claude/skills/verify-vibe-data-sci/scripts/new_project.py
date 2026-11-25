#!/usr/bin/env python3
"""Create a disposable vibe-data-sci project for verification.

Lays down logs/workflow_state.json from the plugin template, a sample sealed
holdout file at data/holdout/<flow>/test.csv, and optionally one entry A flow.
When scripts/scaffold.py exists in the plugin, it runs it first so the project
matches what the init skill creates.

Usage: new_project.py DIR [--flow a1] [--stage N] [--git]
Prints {"project": DIR, "flow": ..., "stage": ...}.
"""
import argparse, json, shutil, subprocess, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[4]

ap = argparse.ArgumentParser(description="Create a disposable vibe-data-sci project.")
ap.add_argument("dir")
ap.add_argument("--flow", help="create an entry A flow with this id")
ap.add_argument("--stage", help="force the flow to this stage (fixture only; bypasses check_stage on purpose)")
ap.add_argument("--git", action="store_true", help="git init the project, as many user projects are")
a = ap.parse_args()
d = Path(a.dir).resolve()
if d.exists() and any(d.iterdir()):
    sys.exit(json.dumps({"error": f"{d} exists and is not empty"}))
d.mkdir(parents=True, exist_ok=True)
scaffold = REPO / "scripts" / "scaffold.py"
if scaffold.is_file():
    r = subprocess.run([sys.executable, str(scaffold), "--project", str(d)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(json.dumps({"error": "scaffold.py failed", "stderr": r.stderr[-2000:]}))
(d / "logs").mkdir(exist_ok=True)
if not (d / "logs/workflow_state.json").exists():
    shutil.copy(REPO / "templates/workflow_state.json", d / "logs/workflow_state.json")
out = {"project": str(d)}
if a.flow:
    r = subprocess.run([sys.executable, str(REPO / "scripts/state.py"), "--project", str(d), "new-flow", "--entry", "A", "--flow", a.flow], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout)
    h = d / "data/holdout" / a.flow
    h.mkdir(parents=True, exist_ok=True)
    (h / "test.csv").write_text("secret_feature,label\n42,1\n")
    out["flow"] = a.flow
    if a.stage:
        sf = d / "logs/workflow_state.json"
        st = json.loads(sf.read_text())
        st["flows"][a.flow]["stage"] = a.stage
        st["flows"][a.flow]["history"].append({"stage": a.stage, "entered_at": "1970-01-01T00:00:00+00:00"})
        sf.write_text(json.dumps(st, indent=2))
    out["stage"] = a.stage or "0"
if a.git:
    subprocess.run(["git", "init", "-q", str(d)], check=True)
print(json.dumps(out))
