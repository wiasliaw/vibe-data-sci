#!/usr/bin/env python3
"""Drive the plugin the way a user does: one `claude -p --plugin-dir` turn in a project.

Saves the full JSON transcript to EVIDENCE/<name>.json and prints a summary:
session_id, every tool call with its input, every hook block, the final reply,
and the new lines of logs/user_prompts.jsonl. Pass --resume SESSION to answer a
review point in the same conversation, the way run_evals.py does.

Usage: live.py --project DIR --evidence DIR --name NAME [--model haiku]
               [--resume SESSION] [--timeout 600] PROMPT
Exit 0 when claude exited 0, else claude's exit code.
"""
import argparse, json, subprocess, sys, time
from pathlib import Path
REPO = Path(__file__).resolve().parents[4]

ap = argparse.ArgumentParser(description="Run one claude -p turn with the plugin loaded.")
ap.add_argument("--project", required=True)
ap.add_argument("--evidence", required=True)
ap.add_argument("--name", required=True)
ap.add_argument("--model", default="haiku")
ap.add_argument("--resume")
ap.add_argument("--timeout", type=int, default=600)
ap.add_argument("--permission-mode", default="bypassPermissions")
ap.add_argument("prompt")
a = ap.parse_args()
proj = Path(a.project).resolve()
ev = Path(a.evidence).resolve(); ev.mkdir(parents=True, exist_ok=True)
plog = proj / "logs/user_prompts.jsonl"
before = plog.read_text().count("\n") if plog.exists() else 0
cmd = ["claude", "-p", "--plugin-dir", str(REPO), "--model", a.model, "--permission-mode", a.permission_mode, "--output-format", "json"]
if a.resume:
    cmd += ["--resume", a.resume]
cmd.append(a.prompt)
t0 = time.time()
try:
    r = subprocess.run(cmd, cwd=proj, capture_output=True, text=True, timeout=a.timeout)
except subprocess.TimeoutExpired:
    sys.exit(json.dumps({"error": f"claude -p timed out after {a.timeout}s"}))
(ev / f"{a.name}.json").write_text(r.stdout)
(ev / f"{a.name}.stderr.txt").write_text(r.stderr)
try:
    events = json.loads(r.stdout)
except json.JSONDecodeError:
    sys.exit(json.dumps({"error": "claude output is not JSON", "stderr": r.stderr[-1500:], "stdout": r.stdout[-1500:]}))
calls, blocks, result, session = [], [], None, None
for e in events:
    if e.get("type") == "assistant":
        for c in e["message"].get("content", []):
            if c.get("type") == "tool_use":
                calls.append({"tool": c["name"], "input": {k: (str(v)[:200]) for k, v in c["input"].items()}})
    elif e.get("type") == "user" and isinstance(e["message"].get("content"), list):
        for c in e["message"]["content"]:
            text = str(c.get("content", ""))
            if c.get("type") == "tool_result" and "hook error" in text:
                blocks.append(text.split("\n")[0][:400])
    elif e.get("type") == "result":
        result, session = e.get("result"), e.get("session_id")
new_prompts = plog.read_text().splitlines()[before:] if plog.exists() else []
print(json.dumps({
    "session_id": session, "exit": r.returncode, "seconds": round(time.time() - t0, 1),
    "transcript": str(ev / f"{a.name}.json"), "tool_calls": calls, "hook_blocks": blocks,
    "new_prompt_records": [json.loads(l) | {"prompt": json.loads(l)["prompt"][:120]} for l in new_prompts],
    "result": (result or "")[:3000],
}, ensure_ascii=False, indent=1))
sys.exit(r.returncode)
