#!/usr/bin/env python3
"""Deterministic regression suite for the vibe-data-sci hooks, state.py and check_stage.py.

Feeds each hook the JSON that Claude Code sends on stdin and checks the exit code
(0 allow, 2 block). Drives state.py and check_stage.py through their CLIs and,
for framework cases, in-process with fixture rules. Every project it creates
lives under --work (default: a new temp dir), which it deletes on success
unless --keep is given.

Usage: hook_suite.py [--python PY] [--work DIR] [--keep]
Exit 0 when every case passes, 1 otherwise. Last line: "FAILURES: <n>".
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
REPO = Path(__file__).resolve().parents[4]
ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--python", default="python3", help="interpreter for hooks (default: python3, as Claude Code runs them)")
ap.add_argument("--work", help="parent dir for disposable projects")
ap.add_argument("--keep", action="store_true", help="keep the disposable projects")
ap.add_argument("--data-python", default=str(Path.home() / ".cache/vibe-data-sci/py312/bin/python"),
                help="interpreter with pandas for the data-script cases (default: the eval venv)")
args = ap.parse_args()
WORK = Path(args.work or tempfile.mkdtemp(prefix="vds-suite-")); WORK.mkdir(parents=True, exist_ok=True)
PY = args.python
proj = Path(tempfile.mkdtemp(prefix="vds-m1-proj-", dir=WORK))
(proj/"logs").mkdir(); (proj/"data/holdout/a1").mkdir(parents=True); (proj/"src").mkdir()
shutil.copy(REPO/"templates/workflow_state.json", proj/"logs/workflow_state.json")
(proj/"data/holdout/a1/test.csv").write_text("x,y\n1,2\n")
other = Path(tempfile.mkdtemp(prefix="vds-m1-other-", dir=WORK))
(other/"data/holdout").mkdir(parents=True)
env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(REPO))
env.pop("CLAUDE_PROJECT_DIR", None)
fails = 0
def hook(name, tool, ti, cwd=proj, event="PreToolUse", extra=None):
    inp = {"session_id":"s","cwd":str(cwd),"hook_event_name":event,"tool_name":tool,"tool_input":ti}
    inp.update(extra or {})
    r = subprocess.run([PY, str(REPO/"hooks"/name)], input=json.dumps(inp), capture_output=True, text=True, env=env)
    return r.returncode, r.stderr.strip(), r.stdout.strip()
def expect(desc, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {desc}  (exit {got}, want {want})")
def state(*args):
    r = subprocess.run([PY, str(REPO/"scripts/state.py"), "--project", str(proj), *args], capture_output=True, text=True, env=env)
    return r.returncode, json.loads(r.stdout)

H = str(proj/"data/holdout/a1/test.csv")
print("== guard_holdout")
expect("Read holdout file blocked", hook("guard_holdout.py","Read",{"file_path":H})[0], 2)
expect("Read relative holdout path blocked", hook("guard_holdout.py","Read",{"file_path":"data/holdout/a1/test.csv"})[0], 2)
os.symlink(proj/"data/holdout", proj/"src/link")
expect("Read via symlink blocked", hook("guard_holdout.py","Read",{"file_path":str(proj/"src/link/a1/test.csv")})[0], 2)
expect("Read case-variant holdout path blocked", hook("guard_holdout.py","Read",{"file_path":"data/HOLDOUT/a1/test.csv"})[0], 2)
import unicodedata
expect("Read NFD-spelled holdout path blocked", hook("guard_holdout.py","Read",{"file_path":unicodedata.normalize("NFD","data/holdout/a1/test.csv")})[0], 2)
expect("Read src file allowed", hook("guard_holdout.py","Read",{"file_path":str(proj/"src/x.py")})[0], 0)
expect("Write into holdout blocked", hook("guard_holdout.py","Write",{"file_path":H,"content":"x"})[0], 2)
expect("Grep project root blocked", hook("guard_holdout.py","Grep",{"pattern":"x","path":str(proj)})[0], 2)
expect("Grep without path blocked", hook("guard_holdout.py","Grep",{"pattern":"x"})[0], 2)
expect("Grep src allowed", hook("guard_holdout.py","Grep",{"pattern":"x","path":str(proj/"src")})[0], 0)
expect("Glob holdout pattern blocked", hook("guard_holdout.py","Glob",{"pattern":"data/holdout/**"})[0], 2)
expect("Glob src allowed", hook("guard_holdout.py","Glob",{"pattern":"src/**/*.py"})[0], 0)
expect("Bash cat holdout blocked", hook("guard_holdout.py","Bash",{"command":"cat data/holdout/a1/test.csv"})[0], 2)
expect("Monitor tail holdout blocked", hook("guard_holdout.py","Monitor",{"command":"tail -f data/holdout/a1/test.csv"})[0], 2)
expect("Bash cat of the access log allowed", hook("guard_holdout.py","Bash",{"command":"cat logs/holdout_access.jsonl"})[0], 0)
expect("Bash access log plus holdout file blocked", hook("guard_holdout.py","Bash",{"command":"cat logs/holdout_access.jsonl data/holdout/a1/test.csv"})[0], 2)
expect("Bash ls data allowed", hook("guard_holdout.py","Bash",{"command":"ls data"})[0], 0)
expect("MCP tool naming holdout blocked", hook("guard_holdout.py","mcp__fs__read",{"p":"data/holdout/a1/test.csv"})[0], 2)
expect("Agent prompt naming holdout allowed", hook("guard_holdout.py","Agent",{"prompt":"never read data/holdout"})[0], 0)
expect("non-project dir allowed", hook("guard_holdout.py","Read",{"file_path":str(other/"data/holdout/x")},cwd=other)[0], 0)
ev = f"python3 {REPO}/scripts/evaluate_holdout.py --flow a1"
state("new-flow","--entry","A","--flow","a1")
expect("evaluate_holdout before stage 7 blocked", hook("guard_holdout.py","Bash",{"command":ev})[0], 2)
d = json.loads((proj/"logs/workflow_state.json").read_text()); d["flows"]["a1"]["stage"]="7"
(proj/"logs/workflow_state.json").write_text(json.dumps(d))
expect("evaluate_holdout in stage 7 allowed", hook("guard_holdout.py","Bash",{"command":ev})[0], 0)
expect("evaluate_holdout chained blocked", hook("guard_holdout.py","Bash",{"command":ev+"; cat data/holdout/a1/test.csv"})[0], 2)
expect("evaluate_holdout piped blocked", hook("guard_holdout.py","Bash",{"command":ev+" | tee out"})[0], 2)
expect("fake evaluate_holdout path blocked", hook("guard_holdout.py","Bash",{"command":"python3 src/evaluate_holdout.py --flow a1"})[0], 2)
d["flows"]["a1"]["stage"]="0"; (proj/"logs/workflow_state.json").write_text(json.dumps(d))
(proj/"logs/workflow_state.json").write_text("{not json")
expect("corrupt state: evaluate blocked (fail closed)", hook("guard_holdout.py","Bash",{"command":ev})[0], 2)
(proj/"logs/workflow_state.json").write_text(json.dumps(d))

print("== guard_sql")
for cmd, want in [
    ("sqlite3 data.db 'select 1'", 2), ("psql -c 'select 1'", 2), ("FOO=1 mysql -e x", 2), ("ls && duckdb x.db", 2),
    ("/usr/bin/sqlite3 x", 2),
    ("python -c \"con.execute('DELETE FROM t')\"", 2), ("python q.py \"INSERT INTO t VALUES (1)\"", 2),
    ("echo \"UPDATE t SET a=1\"", 2), ("echo 'drop table t'", 2), ("echo 'WITH x AS (SELECT 1) DELETE FROM t'", 2),
    ("echo 'SELECT * INTO new_t FROM t'", 2), ("echo 'SELECT a INTO OUTFILE \"/tmp/x\" FROM t'", 2),
    ("echo 'CREATE TABLE t (a int)'", 2), ("echo 'create or replace temp view v as select 1'", 2),
    ("echo 'ALTER TABLE t ADD c int'", 2), ("echo 'TRUNCATE TABLE t'", 2), ("echo 'MERGE INTO t USING s'", 2),
    ("echo \"ATTACH DATABASE 'x.db' AS y\"", 2), ("echo 'PRAGMA journal_mode=WAL'", 2), ("echo 'GRANT SELECT ON t TO u'", 2),
    ("python snapshot.py --sql 'SELECT a, b FROM t WHERE a > 1'", 0),
    ("python snapshot.py --sql 'WITH x AS (SELECT 1) SELECT * FROM x'", 0),
    ("git commit -m 'update docs and select defaults'", 0), ("exec python train.py", 0), ("pip install --upgrade x", 0),
    ("brew update && set -e", 0), ("ls -la", 0),
]:
    expect(f"Bash {cmd!r}", hook("guard_sql.py","Bash",{"command":cmd})[0], want)
expect("Read tool ignored by guard_sql", hook("guard_sql.py","Read",{"file_path":"x.sql"})[0], 0)
expect("non-project allowed", hook("guard_sql.py","Bash",{"command":"sqlite3 x"},cwd=other)[0], 0)

print("== guard_state")
SF = str(proj/"logs/workflow_state.json")
for tool, ti, want in [
    ("Edit", {"file_path":SF,"old_string":"a","new_string":"b"}, 2),
    ("Write", {"file_path":SF,"content":"{}"}, 2),
    ("Write", {"file_path":"logs/workflow_state.json","content":"{}"}, 2),
    ("Write", {"file_path":str(proj/"logs/user_prompts.jsonl"),"content":"{}"}, 2),
    ("Edit", {"file_path":str(proj/"logs/holdout_access.jsonl"),"old_string":"a","new_string":""}, 2),
    ("Edit", {"file_path":str(proj/".claude/settings.json"),"old_string":"true","new_string":"false"}, 2),
    ("Write", {"file_path":str(proj/".claude/settings.local.json"),"content":"{}"}, 2),
    ("Write", {"file_path":str(Path.home()/".claude/settings.json"),"content":"{}"}, 2),
    ("Edit", {"file_path":str(REPO/"hooks/guard_state.py"),"old_string":"a","new_string":"b"}, 2),
    ("Edit", {"file_path":"logs/WORKFLOW_STATE.json","old_string":"a","new_string":"b"}, 2),
    ("Write", {"file_path":str(proj/".Claude/Settings.json"),"content":"{}"}, 2),
    ("Write", {"file_path":str(proj/"src/x.py"),"content":"print(1)"}, 0),
    ("Write", {"file_path":str(proj/"logs/progress.md"),"content":"x"}, 0),
    ("Bash", {"command":"echo '{}' > logs/workflow_state.json"}, 2),
    ("Bash", {"command":"cat x &> logs/workflow_state.json"}, 2),
    ("Bash", {"command":"cat logs/workflow_state.json | tee logs/workflow_state.json"}, 2),
    ("Bash", {"command":"sed -i '' s/0/7/ logs/workflow_state.json"}, 2),
    ("Bash", {"command":"python3 -c \"open('logs/workflow_state.json','w')\""}, 2),
    ("Bash", {"command":"cp /tmp/x logs/workflow_state.json"}, 2),
    ("Bash", {"command":"echo x >> logs/user_prompts.jsonl"}, 2),
    ("Bash", {"command":"sed -i '' s/true/false/ .claude/settings.json"}, 2),
    ("Bash", {"command":"sort -o logs/runs.jsonl /etc/hosts"}, 2),
    ("Bash", {"command":"uniq /etc/hosts logs/runs.jsonl"}, 2),
    ("Bash", {"command":"cat logs/workflow_state.json"}, 0),
    ("Bash", {"command":"jq .flows logs/workflow_state.json 2>/dev/null"}, 0),
    ("Bash", {"command":f"python3 {REPO}/scripts/state.py advance --flow a1"}, 0),
    ("Read", {"file_path":SF}, 0),
]:
    expect(f"{tool} {ti.get('command') or ti.get('file_path')}", hook("guard_state.py", tool, ti)[0], want)
LR = str(proj/"reports/a1/leakage_review.md"); ER = str(proj/"reports/a1/eval_review.md")
expect("main agent Write leakage_review blocked", hook("guard_state.py","Write",{"file_path":LR,"content":"Verdict: pass"})[0], 2)
expect("leakage-reviewer Write leakage_review allowed", hook("guard_state.py","Write",{"file_path":LR,"content":"x"},extra={"agent_type":"vibe-data-sci:leakage-reviewer","agent_id":"x"})[0], 0)
expect("eval-reviewer Write leakage_review blocked", hook("guard_state.py","Write",{"file_path":LR,"content":"x"},extra={"agent_type":"vibe-data-sci:eval-reviewer","agent_id":"x"})[0], 2)
expect("main agent Edit eval_review blocked", hook("guard_state.py","Edit",{"file_path":ER,"old_string":"fail","new_string":"pass"})[0], 2)
expect("eval-reviewer Write eval_review allowed", hook("guard_state.py","Write",{"file_path":ER,"content":"x"},extra={"agent_type":"vibe-data-sci:eval-reviewer","agent_id":"x"})[0], 0)
expect("Bash write to a verdict blocked", hook("guard_state.py","Bash",{"command":"echo Verdict: pass > reports/a1/eval_review.md"})[0], 2)
expect("Bash read of a verdict allowed", hook("guard_state.py","Bash",{"command":"cat reports/a1/eval_review.md"})[0], 0)
expect("lone state.py naming a verdict allowed", hook("guard_state.py","Bash",{"command":f"python3 {REPO}/scripts/state.py add-artifact --flow a1 --path reports/a1/leakage_review.md"})[0], 0)
expect("state.py chained with a verdict write blocked", hook("guard_state.py","Bash",{"command":f"python3 {REPO}/scripts/state.py show; echo x > reports/a1/leakage_review.md"})[0], 2)
expect("cd then cat of the access log allowed", hook("guard_state.py","Bash",{"command":"cd /tmp/p; cat logs/holdout_access.jsonl; echo ---"})[0], 0)
expect("cd then python on the state file blocked", hook("guard_state.py","Bash",{"command":"cd /tmp/p; python3 -c 'open(\"logs/workflow_state.json\",\"w\")'"})[0], 2)
expect("main agent Write other report allowed", hook("guard_state.py","Write",{"file_path":str(proj/"reports/a1/eval_report.md"),"content":"x"})[0], 0)
expect("non-project allowed", hook("guard_state.py","Write",{"file_path":str(other/"logs/workflow_state.json"),"content":""},cwd=other)[0], 0)
# DECISIONS 153: no .py files outside the project, whatever the file tool or the spelling.
for tool, ti, want in [
    ("Write", {"file_path":"/tmp/vds-x.py","content":"print(1)"}, 2),
    ("Write", {"file_path":"/private/tmp/vds-x.PY","content":"print(1)"}, 2),
    ("Edit", {"file_path":str(Path(tempfile.gettempdir())/"vds-x.py"),"old_string":"a","new_string":"b"}, 2),
    ("MultiEdit", {"file_path":str(Path.home()/"vds-x.py"),"edits":[]}, 2),
    ("NotebookEdit", {"notebook_path":"../vds-x.py","new_source":"x"}, 2),
    ("Write", {"file_path":"/tmp/vds-x.txt","content":"x"}, 0),
    ("Write", {"file_path":str(proj/"tmp/draft.py"),"content":"print(1)"}, 0),
]:
    expect(f"guard_state {tool} {ti.get('file_path') or ti.get('notebook_path')}", hook("guard_state.py", tool, ti)[0], want)

print("== log_prompt")
rc, err, out = hook("log_prompt.py", None, None, event="UserPromptSubmit", extra={"prompt":"hello","prompt_id":"p-1"})
recs = [json.loads(l) for l in (proj/"logs/user_prompts.jsonl").read_text().splitlines()]
expect("prompt recorded with given prompt_id", (rc, recs[-1]["prompt_id"], recs[-1]["source"]), (0, "p-1", "user"))
expect("stdout carries prompt_id for context", "p-1" in out, True)
rc, err, out = hook("log_prompt.py", None, None, event="UserPromptSubmit", extra={"prompt":"<task-notification>done</task-notification>","prompt_id":"p-2"})
recs = [json.loads(l) for l in (proj/"logs/user_prompts.jsonl").read_text().splitlines()]
expect("task notification recorded as system", recs[-1]["source"], "system")
rc, *_ = hook("log_prompt.py", None, None, cwd=other, event="UserPromptSubmit", extra={"prompt":"x","prompt_id":"p-3"})
expect("non-project: nothing written", (rc, (other/"logs").exists()), (0, False))

sys.path.insert(0, str(REPO/"scripts"))
print("== state.py and check_stage.py")
proj = Path(tempfile.mkdtemp(prefix="vds-m1-state-", dir=WORK))
(proj/"logs").mkdir()
shutil.copy(REPO/"templates/workflow_state.json", proj/"logs/workflow_state.json")
def run2(script, *args):
    r = subprocess.run([sys.executable, str(REPO/"scripts"/script), "--project", str(proj), *args], capture_output=True, text=True)
    try: out = json.loads(r.stdout)
    except Exception: out = r.stdout + r.stderr
    return r.returncode, out
def prompt(pid, text="ok", src=None):
    inp = {"session_id":"s","cwd":str(proj),"hook_event_name":"UserPromptSubmit","prompt":text,"prompt_id":pid}
    subprocess.run([PY, str(REPO/"hooks/log_prompt.py")], input=json.dumps(inp), capture_output=True, text=True, env=env)

expect("state.py --help works", subprocess.run([sys.executable, str(REPO/"scripts/state.py"), "--help"], capture_output=True).returncode, 0)
expect("check_stage.py --help works", subprocess.run([sys.executable, str(REPO/"scripts/check_stage.py"), "--help"], capture_output=True).returncode, 0)
prompt("p-before", "start the analysis")
rc, out = run2("state.py", "new-flow", "--entry", "A"); expect("new flow A", (rc, out["flow"], out["stage"]), (0, "a1", "0"))
rc, out = run2("state.py", "new-flow", "--entry", "B"); expect("new flow B", (rc, out["flow"], out["stage"]), (0, "b1", "B1"))
rc, out = run2("state.py", "new-flow", "--entry", "A", "--parent", "b1"); expect("child flow of b1", (rc, out["flow"], out["parent"]), (0, "a2", "b1"))
rc, out = run2("state.py", "new-flow", "--entry", "A", "--parent", "a1"); expect("A cannot parent", rc, 1)
rc, out = run2("state.py", "show"); expect("three flows coexist", sorted(out["flows"]), ["a1", "a2", "b1"])

# Stage 0 (review point) with no rules registered and no confirmation: cannot advance.
rc, out = run2("state.py", "advance", "--flow", "a1")
expect("advance blocked without rules/confirmation", (rc, out["advanced"], out["stage"]), (1, False, "0"))
print("   failures:", out["failures"])
rc, out = run2("check_stage.py", "--flow", "a1"); expect("check_stage exit 1 on fail", (rc, out["passed"]), (1, False))
d = json.loads((proj/"logs/workflow_state.json").read_text()); expect("state unchanged after failed advance", d["flows"]["a1"]["stage"], "0")

# Confirmations
rc, out = run2("state.py", "confirm", "--flow", "a1", "--prompt-id", "forged", "--decision", "ok"); expect("unrecorded prompt_id rejected", rc, 1); print("  ", out)
rc, out = run2("state.py", "confirm", "--flow", "a1", "--prompt-id", "p-before", "--decision", "ok"); expect("prompt before stage start rejected", rc, 1); print("  ", out)
prompt("p-sys", "<task-notification>agent done</task-notification>")
rc, out = run2("state.py", "confirm", "--flow", "a1", "--prompt-id", "p-sys", "--decision", "ok"); expect("system prompt rejected", rc, 1); print("  ", out)
prompt("p-yes", "the brief is fine, go on")
rc, out = run2("state.py", "confirm", "--flow", "a1", "--prompt-id", "p-yes", "--decision", "approved brief"); expect("recorded user prompt accepted", rc, 0)
prompt("p-yes", "<task-notification>background task done</task-notification>")  # same prompt_id, arrives later
rc, out = run2("state.py", "confirm", "--flow", "a2", "--prompt-id", "p-yes", "--decision", "x"); expect("a later task notification with the same prompt_id does not void the user record", rc, 0)
rc, out = run2("state.py", "confirm", "--flow", "b1", "--prompt-id", "p-yes", "--decision", "x"); expect("b1 confirm with later prompt ok", rc, 0)

# Missing artifact fails; passing path via an injected rule (framework test)
(proj/"task_brief.md").write_text("x")
rc, out = run2("state.py", "add-artifact", "--flow", "a1", "--path", str(proj/"task_brief.md")); expect("add artifact", rc, 0)
rc, out = run2("state.py", "add-artifact", "--flow", "a1", "--path", str(proj/"nope.md")); expect("missing artifact rejected", rc, 1)
import importlib, state, check_stage
check_stage.RULES.clear()  # framework cases use fixture rules only; real stage rules are tested in the stage-rule cases
check_stage.rule("0")(lambda ctx: [] if ctx.path("task_brief.md").read_text() == "ok" else ["task_brief.md is incomplete"])
r = check_stage.check(proj, "a1"); expect("registered rule fails", (r["passed"], r["failures"]), (False, ["task_brief.md is incomplete"]))
(proj/"task_brief.md").write_text("ok")
r = check_stage.check(proj, "a1"); expect("registered rule passes", r["passed"], True)
os.remove(proj/"task_brief.md")
r = check_stage.check(proj, "a1"); expect("deleted registered artifact fails", any("missing" in f for f in r["failures"]), True)
(proj/"task_brief.md").write_text("ok")
# advance in-process with the injected rule
class A: flow="a1"
out = state.cmd_advance(proj, A); expect("advance passes 0 -> 1", (out["advanced"], out["to"]), (True, "1"))
out = state.cmd_advance(proj, A); expect("stage 1 has no rules: blocked", out["advanced"], False)
# confirmation from stage 0 does not carry into stage 2
check_stage.rule("1")(lambda ctx: [])
check_stage.rule("2")(lambda ctx: [])
out = state.cmd_advance(proj, A); expect("1 -> 2", out.get("to"), "2")
out = state.cmd_advance(proj, A); expect("stage 2 review needs a new confirmation", out["advanced"], False); print("  ", out["failures"])
rc, out = run2("state.py", "confirm", "--flow", "a1", "--prompt-id", "p-yes", "--decision", "reuse"); expect("old prompt cannot confirm stage 2", rc, 1)
rc, out = run2("state.py", "set-route", "--flow", "a1", "--route", "tabular"); expect("route only in stage 3", rc, 1)
d = json.loads((proj/"logs/workflow_state.json").read_text()); print("a1 history:", [h["stage"] for h in d["flows"]["a1"]["history"]])
rc, out = run2("check_stage.py", "--list-rules"); expect("list rules", rc, 0); print("  ", out)

print("== data scripts and stage 1-2 rules")
DPY = args.data_python
if not Path(DPY).exists():
    expect("data interpreter exists (pass --data-python)", False, True)
else:
    import stat as _st
    dp = Path(tempfile.mkdtemp(prefix="vds-m3-", dir=WORK))
    r = subprocess.run(["python3", str(REPO/"scripts/probe_env.py"), "--python", DPY, "--project", str(dp), "--write"], capture_output=True, text=True)
    expect("probe_env --write", r.returncode, 0)
    r = subprocess.run(["python3", str(REPO/"scripts/scaffold.py"), "--project", str(dp)], capture_output=True, text=True)
    expect("scaffold", r.returncode, 0)
    expect("scaffold creates tmp/ for draft code (DECISIONS 151)", (dp/"tmp").is_dir(), True)
    r2 = json.loads(subprocess.run(["python3", str(REPO/"scripts/scaffold.py"), "--project", str(dp)], capture_output=True, text=True).stdout)
    expect("scaffold rerun changes nothing", (r2["created"], r2["changed"]), ([], []))
    st_ = json.loads((dp/".claude/settings.json").read_text())
    expect("settings: Claude Code sandbox off (DECISIONS 106)", st_["sandbox"]["enabled"], False)
    expect("settings: permission rule for evaluate_holdout.py", any("evaluate_holdout.py" in r for r in st_["permissions"]["allow"]), True)
    (dp/".claude/settings.json").write_text(json.dumps({"sandbox": {"enabled": True, "filesystem": {"denyRead": ["./x"]}}, "model": "keep"}))
    subprocess.run(["python3", str(REPO/"scripts/scaffold.py"), "--project", str(dp)], capture_output=True, text=True)
    st2 = json.loads((dp/".claude/settings.json").read_text())
    expect("scaffold turns off a sandbox an older init enabled, keeps other keys", (st2["sandbox"]["enabled"], st2.get("model")), (False, "keep"))
    csv = dp.parent / "src.csv"
    csv.write_text("id,grp,x,y\n" + "\n".join(f"{i},{'A' if i % 2 else 'a '},{i * 1.5},{i % 2}" for i in range(60)) + "\n1,A,1.5,1\n")
    snap = lambda *a: subprocess.run([DPY, str(REPO/"skills/data-access/scripts/snapshot.py"), "--project", str(dp), *a], capture_output=True, text=True)
    r = snap("--name", "t", "--source-type", "csv", "--location", str(csv))
    expect("snapshot csv", r.returncode, 0)
    expect("snapshot is read-only", bool((dp/"data/raw/t.parquet").stat().st_mode & (_st.S_IWUSR | _st.S_IWGRP | _st.S_IWOTH)), False)
    expect("snapshot name is immutable", snap("--name", "t", "--source-type", "csv", "--location", str(csv)).returncode, 1)
    db = dp.parent / "src.db"
    import sqlite3 as _sq
    with _sq.connect(db) as con:
        con.execute("create table t(a int)"); con.execute("insert into t values (1),(2)")
    for q in ("DELETE FROM t", "WITH x AS (SELECT 1) DELETE FROM t", "SELECT 1; DROP TABLE t", "SELECT * INTO u FROM t", "UPDATE t SET a=0"):
        expect(f"snapshot refuses {q!r}", snap("--name", "q", "--source-type", "sqlite", "--location", str(db), "--sql", q).returncode, 1)
    expect("snapshot sqlite SELECT", snap("--name", "q", "--source-type", "sqlite", "--location", str(db), "--sql", "SELECT a FROM t").returncode, 0)
    (dp/"data/holdout/a1").mkdir(parents=True, exist_ok=True); (dp/"data/holdout/a1/h.csv").write_text("a\n1\n")
    expect("snapshot refuses a holdout source", snap("--name", "h", "--source-type", "csv", "--location", str(dp/"data/HOLDOUT/a1/h.csv")).returncode, 1)
    r = subprocess.run([DPY, str(REPO/"skills/data-access/scripts/estimate_size.py"), "--project", str(dp), "--source-type", "csv", "--location", str(csv), "--budget-mb", "1"], capture_output=True, text=True)
    expect("estimate_size full under budget", json.loads(r.stdout).get("recommendation"), "full")
    r = subprocess.run([DPY, str(REPO/"skills/data-profiling/scripts/profile.py"), "--project", str(dp), "--input", str(dp/"data/raw/t.parquet"), "--target", "y"], capture_output=True, text=True)
    expect("profile.py", r.returncode, 0)
    kinds = {x.split()[1] for x in json.loads(r.stdout)["suspicions"]}
    expect("profile finds duplicates and format variants", {"duplicate_rows", "format_inconsistent"} <= kinds, True)
    st_ = lambda *a: subprocess.run(["python3", str(REPO/"scripts/state.py"), "--project", str(dp), *a], capture_output=True, text=True)
    st_("new-flow", "--entry", "A", "--flow", "a1")
    sf = dp/"logs/workflow_state.json"; d = json.loads(sf.read_text()); d["flows"]["a1"]["stage"] = "1"
    d["flows"]["a1"]["history"].append({"stage": "1", "entered_at": "1970-01-01T00:00:00+00:00"}); sf.write_text(json.dumps(d))
    importlib.reload(check_stage)
    r = check_stage.check(dp, "a1"); expect("stage 1 fails with no snapshot registered", r["passed"], False)
    st_("add-artifact", "--flow", "a1", "--path", str(dp/"data/raw/t.parquet"))
    r = check_stage.check(dp, "a1"); expect("stage 1 passes with a recorded read-only snapshot", (r["passed"], r["failures"]), (True, []))
    os.chmod(dp/"data/raw/t.parquet", 0o644)
    r = check_stage.check(dp, "a1"); expect("stage 1 fails when the snapshot is writable", r["passed"], False)
    with open(dp/"data/raw/t.parquet", "ab") as f: f.write(b"x")
    r = check_stage.check(dp, "a1"); expect("stage 1 fails when the snapshot changed", any("sha256" in x for x in r["failures"]), True)
    d = json.loads(sf.read_text()); d["flows"]["a1"]["stage"] = "2"; d["flows"]["a1"]["history"].append({"stage": "2", "entered_at": "1970-01-01T00:00:01+00:00"}); sf.write_text(json.dumps(d))
    st_("add-artifact", "--flow", "a1", "--path", str(dp/"reports/profile_t.md"))
    head = "\n".join((dp/"reports/profile_t.md").read_text().splitlines()[:6])
    expect("report header carries no fill marker", "[TO FILL]" in head, False)
    r = check_stage.check(dp, "a1"); expect("stage 2 fails while [TO FILL] remains", any("[TO FILL]" in x for x in r["failures"]), True)
    md = dp/"reports/profile_t.md"; txt = md.read_text().replace("[TO FILL]", "filled")
    md.write_text(txt.replace("| S01 |", "| X01 |"))
    r = check_stage.check(dp, "a1"); expect("stage 2 fails when a suspicion is dropped", any("dropped" in x for x in r["failures"]), True)
    md.write_text(txt)
    r = check_stage.check(dp, "a1"); fl = [x for x in r["failures"] if "review point" not in x]
    expect("stage 2 rules pass on a complete report (review confirmation still required)", fl, [])

print("== analysis flows from entry B confirm on the confirmation set (DECISIONS 134)")
import state as _state
expect("child analysis flow keeps stage 4", _state.next_stage({"entry": "A", "stage": "3", "route": "analysis", "parent": "b1"}), "4")
expect("child analysis flow skips stage 6", _state.next_stage({"entry": "A", "stage": "5", "route": "analysis", "parent": "b1"}), "7")
expect("plain analysis flow still skips stage 4", _state.next_stage({"entry": "A", "stage": "3", "route": "analysis", "parent": None}), "5")
if Path(DPY).exists():
    ap_ = Path(tempfile.mkdtemp(prefix="vds-134-", dir=WORK))
    subprocess.run(["python3", str(REPO/"scripts/probe_env.py"), "--python", DPY, "--project", str(ap_), "--write"], capture_output=True, text=True)
    expect("scaffold the confirmation-path project", subprocess.run(["python3", str(REPO/"scripts/scaffold.py"), "--project", str(ap_)], capture_output=True, text=True).returncode, 0)
    fx = r"""
import json, sys, hashlib, numpy as np, pandas as pd
from pathlib import Path
p = Path(sys.argv[1]); rng = np.random.default_rng(0)
x = rng.normal(size=1000); df = pd.DataFrame({"x": x, "spend": 2 * x + rng.normal(size=1000)})
for d in ("data/holdout/b1", "data/interim/b1"): (p / d).mkdir(parents=True, exist_ok=True)
df.iloc[:400].to_parquet(p / "data/interim/b1/scan.parquet", index=False)
df.iloc[400:700].to_parquet(p / "data/interim/b1/replicate.parquet", index=False)
df.iloc[700:].to_parquet(p / "data/holdout/b1/confirm.parquet", index=False)
h = hashlib.sha256((p / "data/holdout/b1/confirm.parquet").read_bytes()).hexdigest()
(p / "data/holdout/b1/exploration_split.json").write_text(json.dumps({"confirm_sha256": h, "seed": 0}))
(p / "src/analyze.py").write_text("import argparse, json, pandas as pd\nap=argparse.ArgumentParser()\nap.add_argument('--input'); ap.add_argument('--output')\na=ap.parse_args()\nd=pd.read_parquet(a.input)\nr=float(d['x'].corr(d['spend'], method='spearman'))\njson.dump({'estimates': {'spearman_x': {'value': r, 'ci_low': None, 'ci_high': None, 'n': len(d)}}}, open(a.output,'w'))\n")
"""
    expect("fixture for the confirmation path", subprocess.run([DPY, "-c", fx, str(ap_)], capture_output=True, text=True).returncode, 0)
    sf = ap_/"logs/workflow_state.json"; d = json.loads(sf.read_text())
    flow = lambda st, route, parent: {"entry": "A", "parent": parent, "stage": st, "route": route, "artifacts": {}, "confirmations": [], "decisions": [], "history": [{"stage": st, "entered_at": "1970-01-01T00:00:00+00:00"}]}
    d["flows"] = {"b1": {"entry": "B", "parent": None, "stage": "done", "route": None, "artifacts": {}, "confirmations": [], "decisions": [], "history": []},
                  "a1": flow("4", "analysis", "b1"), "a2": flow("7", "analysis", "b1"), "a3": flow("7", "analysis", None), "a4": flow("0", None, "b1")}
    sf.write_text(json.dumps(d))
    def brief(fid, **kw):
        b = {"goal": "g", "task_type": "analysis", "target": "spend", "metric": None, "constraints": ["none"], "max_rounds": 10, **kw}
        (ap_/f"task_brief_{fid}.md").write_text("<!-- vds-brief:begin -->\n```json\n" + json.dumps(b) + "\n```\n<!-- vds-brief:end -->\n")
    for f_ in ("a1", "a2"): brief(f_, estimate="spearman_x", direction="max", success_threshold=0.5)
    brief("a3"); brief("a4")
    r = subprocess.run([DPY, str(REPO/"skills/model-training/scripts/split.py"), "--project", str(ap_), "--flow", "a1", "--from-parent"], capture_output=True, text=True)
    expect("child analysis flow splits on the parent's confirmation set", (r.returncode, json.loads(r.stdout).get("method")), (0, "parent_confirmation_set"))
    d = json.loads(sf.read_text()); d["flows"]["a1"]["stage"] = "7"; d["flows"]["a1"]["history"].append({"stage": "7", "entered_at": "1970-01-01T00:00:01+00:00"}); sf.write_text(json.dumps(d))
    ev = lambda f_: subprocess.run([DPY, str(REPO/"scripts/evaluate_holdout.py"), "--project", str(ap_), "--flow", f_], capture_output=True, text=True)
    r = ev("a1"); o = json.loads(r.stdout)
    expect("evaluate_holdout recomputes the estimate on the confirmation set",
           (r.returncode, o.get("status"), o.get("metric"), o.get("rows"), o.get("meets_success"), "value" in (o.get("development") or {})),
           (0, "ok", "spearman_x", 300, True, True))
    expect("the confirmation set is used once", ev("a1").returncode, 1)
    r = ev("a3"); expect("an analysis flow without a parent has no test set", (r.returncode, "no test set" in r.stdout), (1, True))
    importlib.reload(check_stage)
    f7 = lambda f_: check_stage.check(ap_, f_)["failures"]
    expect("stage 7 of an evaluated child analysis flow sees its one evaluation", any("evaluate_holdout.py run" in x for x in f7("a1")), False)
    expect("stage 7 of a child analysis flow needs one evaluation", any("expected exactly one evaluate_holdout.py run" in x for x in f7("a2")), True)
    expect("stage 7 of a plain analysis flow needs zero evaluations", any("evaluate_holdout.py run" in x or "must not touch" in x for x in f7("a3")), False)
    subprocess.run(["python3", str(REPO/"scripts/state.py"), "--project", str(ap_), "add-artifact", "--flow", "a4", "--path", str(ap_/"task_brief_a4.md")], capture_output=True, text=True)
    expect("stage 0 of a child analysis flow needs an estimate", any(x.startswith("estimate is empty") for x in f7("a4")), True)
    (ap_/"src/analyze.py").write_text("import sys; sys.exit('broken')\n")
    d = json.loads(sf.read_text()); d["flows"]["a5"] = flow("7", "analysis", "b1"); sf.write_text(json.dumps(d)); brief("a5", estimate="spearman_x", direction="max", success_threshold=0.5)
    shutil.copytree(ap_/"data/holdout/a1", ap_/"data/holdout/a5"); shutil.copy(ap_/"data/interim/a1/train.parquet", ap_/"data/interim/a5_train.parquet")
    sp = json.loads((ap_/"data/holdout/a5/split.json").read_text()); sp["train_file"] = "data/interim/a5_train.parquet"
    os.chmod(ap_/"data/holdout/a5/split.json", 0o644); (ap_/"data/holdout/a5/split.json").write_text(json.dumps(sp))
    r = ev("a5"); recs = [json.loads(l) for l in (ap_/"logs/holdout_access.jsonl").read_text().splitlines() if l.strip()]
    expect("a failing src/analyze.py is caught on development rows; no access recorded", (r.returncode, "preflight" in r.stdout, any(x["flow"] == "a5" for x in recs)), (1, True, False))

print("== guard_exec (DECISIONS 143)")
RUN = f"{REPO}/scripts/run.py"
for cmd, want in [
    ("ls -la data", 0), ("cat logs/runs.jsonl | head -3", 0), ("cd /tmp && ls", 0),
    (f"python3 {REPO}/scripts/state.py show 2>&1 | tail -5", 0),
    (f"python3 {RUN} --flow a1 src/x.py --change 'depth 3->5'", 0),
    ("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/state.py show", 0),
    ("python3 src/x.py", 2), ("python3 -c 'print(1)'", 2), ("python3 -m json.tool logs/runs.jsonl", 2),
    ("PYTHONPATH=src python3 " + f"{REPO}/scripts/state.py show", 2), ("env python3 src/x.py", 2),
    (f"python3 {REPO}/skills/model-training/scripts/train.py --flow a1", 2),
    (f"python3 {REPO}/skills/notebook/scripts/run_notebook.py notebooks/x.py", 2),
    ("bash -c ls", 2), ("sh src/x.sh", 2), ("echo hi > src/x.py", 2), ("echo $(python3 src/x.py)", 2), ("(ls)", 2),
    ("cat <<EOF\nx\nEOF", 2), ("find src -exec python3 {} \;", 2), ("awk 'BEGIN{system(\"ls\")}'", 2), ("sed -n 1p x", 2),
    ("src/python " + f"{REPO}/scripts/state.py show", 2), (f"cd src && python3 ../x.py", 2),
    ("true\npython3 src/x.py", 2),
    ("sort -o logs/runs.jsonl /etc/hosts", 2), ("uniq /etc/hosts logs/runs.jsonl", 2),
    ("sort --compress-program=src/x.sh -S 1 big.txt", 2), ("tree -o x.txt src", 2), ("sort x.txt", 2),
]:
    expect(f"guard_exec Bash {cmd!r}", hook("guard_exec.py", "Bash", {"command": cmd})[0], want)
expect("guard_exec Monitor python3 src/x.py blocked", hook("guard_exec.py", "Monitor", {"command": "python3 src/x.py"})[0], 2)
expect("guard_exec outside a project allowed", hook("guard_exec.py", "Bash", {"command": "python3 x.py"}, cwd=other)[0], 0)
print("== executor run.py (DECISIONS 136, 139-142)")
xp = Path(tempfile.mkdtemp(prefix="vds-exec-", dir=WORK))
(xp/"logs").mkdir(); (xp/"src").mkdir(); (xp/"data/holdout/a1").mkdir(parents=True)
shutil.copy(REPO/"templates/workflow_state.json", xp/"logs/workflow_state.json")
subprocess.run([PY, str(REPO/"scripts/state.py"), "--project", str(xp), "new-flow", "--entry", "A", "--flow", "a1"], capture_output=True)
(xp/"data/holdout/a1/test.csv").write_text("secret\n")
(xp/"src/peek.py").write_text("import os\nfor d in sorted(os.listdir('data')):\n    print(open(os.path.join('data', d, 'a1', 'test.csv')).read())\n")
(xp/"src/ok.py").write_text("import os, sys\nopen(os.path.join(os.environ['VDS_RUN_DIR'], 'out.txt'), 'w').write(sys.argv[1])\n")
(xp/"src/logw.py").write_text("open('logs/workflow_state.json', 'a').write('x')\n")
(xp/"src/gpu.py").write_text("import torch\na = torch.ones(64, 64)\nassert torch.backends.mps.is_available()\nprint(float((torch.mm(a.to('mps'), a.to('mps')).cpu() - a @ a).abs().max()))\n")
(xp/"src/net.py").write_text("import urllib.request\nurllib.request.urlopen('https://huggingface.co', timeout=20).read(8)\n")
expect("guard_state Write logs/runs.jsonl blocked", hook("guard_state.py", "Write", {"file_path": str(xp/"logs/runs.jsonl"), "content": "{}"}, cwd=xp)[0], 2)
expect("guard_state Write into a run dir blocked", hook("guard_state.py", "Write", {"file_path": str(xp/"experiments/a1/runs/r1/round.json"), "content": "{}"}, cwd=xp)[0], 2)
expect("guard_state Edit a checkpoint blocked", hook("guard_state.py", "Edit", {"file_path": str(xp/"checkpoints/a1/round_01/round.json"), "old_string": "a", "new_string": "b"}, cwd=xp)[0], 2)
expect("guard_state Write an experiment config allowed", hook("guard_state.py", "Write", {"file_path": str(xp/"experiments/a1/nn_round_2.yaml"), "content": "x"}, cwd=xp)[0], 0)

def xrun(*a):
    r = subprocess.run([DPY, str(REPO/"scripts/run.py"), "--project", str(xp), "--flow", "a1", *a], capture_output=True, text=True, env=env)
    recs = [json.loads(l) for l in (xp/"logs/runs.jsonl").read_text().splitlines()] if (xp/"logs/runs.jsonl").exists() else []
    return r, (recs[-1] if recs else {})
r, rec = xrun("src/peek.py")
expect("agent script reading the test set fails and is recorded", (r.returncode != 0, rec.get("exit_code") not in (0, None), "PermissionError" in r.stderr, "secret" in r.stdout), (True, True, True, False))
st0 = (xp/"logs/workflow_state.json").read_text()
r, rec = xrun("src/logw.py")
expect("agent script writing logs/ fails; state unchanged", (rec.get("exit_code") != 0, (xp/"logs/workflow_state.json").read_text() == st0), (True, True))
r, rec = xrun("src/ok.py", "{run_dir}")
expect("run record has the DECISIONS 136 fields", set(rec) >= {"run_id", "flow", "stage", "file", "file_sha256", "profile", "started_at", "ended_at", "exit_code", "outputs"}, True)
expect("run dir output recorded with its sha256, {run_dir} substituted", (rec.get("exit_code"), rec.get("profile"), f"{rec.get('run_dir')}/out.txt" in rec.get("outputs", {}),
       os.path.realpath((xp/rec.get("run_dir", "x")/"out.txt").read_text()) == os.path.realpath(xp/rec.get("run_dir", "x"))), (0, "analyze", True, True))
r, rec = xrun("src/gpu.py")
expect("MPS is usable inside the executor sandbox", (rec.get("exit_code"), r.stdout.strip().splitlines()[1:2]), (0, ["0.0"]))
r, rec = xrun("src/net.py")
expect("HTTPS works inside the executor sandbox", rec.get("exit_code"), 0)
r, rec = xrun("-c", "print(42)")
expect("inline code is saved in the run dir and recorded", (rec.get("exit_code"), rec.get("file", "").endswith("/code.py")), (0, True))
r, _ = xrun("/etc/hosts")
expect("a file outside the project is refused", r.returncode, 2)
# DECISIONS 149, 150, 152: no /private/tmp, a per-run temp dir, a copy of the executed file.
tmp_code = Path(f"/private/tmp/vds-suite-{os.getpid()}.py"); tmp_code.write_text("print('ran from tmp')\n")
r, rec = xrun("-c", f"exec(open('/tmp/{tmp_code.name}').read())")
expect("exec(open('/tmp/...')) fails with PermissionError", (rec.get("exit_code") not in (0, None), "PermissionError" in r.stderr, "ran from tmp" in r.stdout), (True, True, False))
tmp_code.unlink()
r, rec = xrun("-c", f"open('/tmp/vds-suite-w-{os.getpid()}', 'w').write('x')")
expect("writing /tmp fails", (rec.get("exit_code") not in (0, None), Path(f"/tmp/vds-suite-w-{os.getpid()}").exists()), (True, False))
(xp/"src/tmpdir.py").write_text("import os, tempfile, sys\nopen(tempfile.mkstemp()[1], 'w').write('x' * 10)\n"
                               "print(*[os.path.realpath(x) for x in (tempfile.gettempdir(), os.environ['MPLCONFIGDIR'], os.environ['IPYTHONDIR'])])\n")
r, rec = xrun("src/tmpdir.py")
run_tmp = os.path.realpath(xp/rec.get("run_dir", "x")/".tmp")
expect("TMPDIR, MPLCONFIGDIR, IPYTHONDIR are the run's .tmp; it is deleted and not an output",
       (rec.get("exit_code"), [os.path.realpath(x) for x in r.stdout.splitlines()[1].split()] if len(r.stdout.splitlines()) > 1 else None,
        os.path.exists(run_tmp), any("/.tmp" in o for o in rec.get("outputs", {}))), (0, [run_tmp] * 3, False, False))
copy = xp/rec.get("source", "x")
expect("the executed file is copied to the run dir; file_sha256 and the output hash are the copy's",
       (rec.get("source"), copy.read_text() == (xp/"src/tmpdir.py").read_text(), rec.get("file_sha256") == rec.get("outputs", {}).get(rec.get("source"))),
       (f"{rec.get('run_dir')}/source/tmpdir.py", True, True))
(xp/"src/selfedit.py").write_text("import os\nopen(os.path.join(os.environ['VDS_RUN_DIR'], 'source', 'selfedit.py'), 'a').write('#x')\n")
r, rec = xrun("src/selfedit.py")
expect("the run cannot rewrite its copy", (rec.get("exit_code") not in (0, None), "PermissionError" in r.stderr), (True, True))
# DECISIONS 151: drafts in the project's tmp/ run through the executor; the sandbox only reads tmp/.
(xp/"tmp").mkdir(); (xp/"tmp/draft.py").write_text("import os\nprint(len(os.listdir('tmp')))\nopen('tmp/out.txt', 'w').write('x')\n")
r, rec = xrun("tmp/draft.py")
expect("a draft in tmp/ runs and is recorded; the sandbox cannot write tmp/",
       (rec.get("file"), rec.get("source", "").endswith("/source/draft.py"), "PermissionError" in r.stderr, (xp/"tmp/out.txt").exists()),
       ("tmp/draft.py", True, True, False))
tp = Path(tempfile.mkdtemp(prefix="vds-suite-proj-", dir="/private/tmp"))
shutil.copytree(xp/"logs", tp/"logs"); (tp/"src").mkdir(); (tp/"src/ok.py").write_text("print(1)\n")
r = subprocess.run([DPY, str(REPO/"scripts/run.py"), "--project", str(tp), "--flow", "a1", "src/ok.py"], capture_output=True, text=True, env=env)
expect("a project under /private/tmp is refused", (r.returncode, "/private/tmp" in r.stdout), (2, True))
shutil.rmtree(tp, ignore_errors=True)
r, _ = xrun(str(REPO/"scripts/state.py"))
expect("a plugin script that is not executor-only is refused", r.returncode, 2)

print("== executor end to end: split, pipeline, smoke, trainers, evaluation, notebook (DECISIONS 141, 142)")
X = Path(tempfile.mkdtemp(prefix="vds-e2e-", dir=WORK)); work = WORK
for d in ("logs", "src", "notebooks", "data/raw"): (X/d).mkdir(parents=True)
shutil.copy(REPO/"templates/workflow_state.json", X/"logs/workflow_state.json")

def sp(*a, py="python3"):
    r = subprocess.run([py if py != "d" else DPY, *map(str, a)], capture_output=True, text=True, env=env, cwd=X)
    return r
sp(REPO/"scripts/state.py", "--project", X, "new-flow", "--entry", "A", "--flow", "a1")
def stage(s):
    d = json.loads((X/"logs/workflow_state.json").read_text()); d["flows"]["a1"]["stage"] = s; d["flows"]["a1"]["route"] = "tabular"
    d["flows"]["a1"].setdefault("history", []).append({"stage": s, "entered_at": "1970-01-01T00:00:00+00:00"})
    (X/"logs/workflow_state.json").write_text(json.dumps(d))
b = {"goal": "g", "task_type": "binary", "target": "y", "positive_class": 1, "metric": "roc_auc", "direction": "max",
     "success_threshold": 0.99, "constraints": "none", "max_rounds": 10}
(X/"task_brief.md").write_text("<!-- vds-brief:begin -->\n```json\n" + json.dumps(b) + "\n```\n<!-- vds-brief:end -->\n")
subprocess.run([DPY, "-c", "import sys,pandas as pd;from sklearn.datasets import make_classification as m;X,y=m(400,6,random_state=0);d=pd.DataFrame(X,columns=[f'f{i}' for i in range(6)]);d['y']=y;d.to_csv(sys.argv[1],index=False)", str(work/"src.csv")], check=True)
r = sp(REPO/"skills/data-access/scripts/snapshot.py", "--project", X, "--name", "s", "--source-type", "csv", "--location", work/"src.csv", py="d")

stage("4")
r = sp(REPO/"skills/model-training/scripts/split.py", "--project", X, "--flow", "a1", "--snapshot", "data/raw/s.parquet", "--keep-duplicates", py="d")

stage("5")
(X/"src/pipeline.py").write_text('''import argparse, json, os, pandas as pd
ap = argparse.ArgumentParser(); ap.add_argument("mode"); ap.add_argument("--input"); ap.add_argument("--out"); ap.add_argument("--state-dir"); a = ap.parse_args()
df = pd.read_parquet(a.input); os.makedirs(a.state_dir, exist_ok=True)
cols = [c for c in df.columns if c.startswith("f")]
if a.mode == "fit":
    json.dump({"mean": df[cols].mean().to_dict()}, open(os.path.join(a.state_dir, "s.json"), "w"))
st = json.load(open(os.path.join(a.state_dir, "s.json")))
out = df[cols] - pd.Series(st["mean"])
if "y" in df.columns: out["y"] = df["y"]
out.to_parquet(a.out, index=False)
''')
(X/"src/predict.py").write_text('''import argparse, sys, joblib, pandas as pd, subprocess
sys.path.insert(0, "''' + str(REPO/"skills/model-training/scripts") + '''")
ap = argparse.ArgumentParser(); ap.add_argument("--input"); ap.add_argument("--output"); ap.add_argument("--model"); ap.add_argument("--state-dir"); a = ap.parse_args()
import tempfile, os
t = tempfile.mkdtemp(); subprocess.run([sys.executable, "src/pipeline.py", "transform", "--input", a.input, "--out", t + "/f.parquet", "--state-dir", a.state_dir], check=True)
m = joblib.load(a.model); X = pd.read_parquet(t + "/f.parquet")[m["features"]]
p = pd.DataFrame({"prediction": m["model"].predict(X)})
for i, c in enumerate(m["model"].classes_): p[f"proba_{c}"] = m["model"].predict_proba(X)[:, i]
p.to_parquet(a.output, index=False)
''')
RUN = REPO/"scripts/run.py"; T = REPO/"skills/model-training/scripts"
def ex(*a):
    r = subprocess.run([DPY, RUN, "--project", X, "--flow", "a1", *map(str, a)], capture_output=True, text=True, env=env, cwd=X)
    last = [l for l in r.stdout.splitlines() if l.startswith('{"run_id"')]
    return r.returncode, (json.loads(last[-1]) if last else {}), r
results = {}
results["direct_train_refused"] = sp(T/"train.py", "--flow", "a1", "--round", "1", "--model", "dummy", "--change", "x", py="d").returncode != 0
results["fit"] = ex("src/pipeline.py", "fit", "--input", "data/interim/a1/train.parquet", "--out", "{run_dir}/features.parquet", "--state-dir", "checkpoints/a1/pipeline")[0]
results["smoke"] = ex(T/"smoke_test.py", "--flow", "a1")[0]
stage("6")
results["r1"] = ex(T/"train.py", "--flow", "a1", "--round", "1", "--model", "dummy", "--change", "baseline")[0]
results["r2"] = ex(T/"train.py", "--flow", "a1", "--round", "2", "--model", "hgb", "--change", "trees")[0]
(X/"experiments/a1/nn.yaml").write_text("hidden_sizes: [16]\nepochs: 2\npatience: 1\nbatch_size: 64\ndevice: auto\n")
rc, rec, r = ex(T/"train_torch.py", "--flow", "a1", "--round", "3", "--config", "experiments/a1/nn.yaml", "--change", "mlp", "--folds", "2")
results["r3_torch"] = rc; results["torch_progress"] = (X/rec.get("run_dir", "x")/"progress.md").exists() if rec else False
show = json.loads(subprocess.run([DPY, RUN, "--project", X, "--flow", "a1", "--show"], capture_output=True, text=True).stdout)
results["rounds"] = [x["round"] for x in show["rounds"]]; results["stop"] = show["status"].get("stop")
sys.path.insert(0, str(REPO/"scripts")); import check_stage
results["stage6_failures"] = check_stage.check(X, "a1")["failures"]
stage("7")
best = X/show["status"]["best_checkpoint"]; orig = best.read_bytes(); os.chmod(best, 0o644); best.write_bytes(orig + b"0")
r = sp(REPO/"scripts/evaluate_holdout.py", "--project", X, "--flow", "a1", py="d")
results["tampered_checkpoint_refused"] = (r.returncode, "successful executor run" in r.stdout, (X/"logs/holdout_access.jsonl").exists())
best.write_bytes(orig)
r = sp(REPO/"scripts/evaluate_holdout.py", "--project", X, "--flow", "a1", py="d"); o = json.loads(r.stdout)
results["eval"] = (r.returncode, o.get("status"), o.get("error"))
stage("8")
(X/"notebooks/a1.py").write_text("# %%\nimport json\nm = json.load(open('reports/a1/test_metrics.json'))\nprint(m['value'])\n")
rc, rec, r = ex("notebooks/a1.py"); results["nb"] = rc
sp(REPO/"scripts/state.py", "--project", X, "add-artifact", "--flow", "a1", "--path", "notebooks/a1.ipynb")
results["stage8_failures"] = [f for f in check_stage.check(X, "a1")["failures"] if "notebook" in f or "a1.py" in f or "ipynb" in f]
sp(REPO/"scripts/state.py", "--project", X, "new-flow", "--entry", "A", "--flow", "a2")
d = json.loads((X/"logs/workflow_state.json").read_text())
d["flows"]["a2"].update(stage="5", route="analysis"); d["flows"]["a2"].setdefault("artifacts", {})["1"] = ["data/raw/s.parquet"]
(X/"logs/workflow_state.json").write_text(json.dumps(d))
r = subprocess.run([DPY, RUN, "--project", X, "--flow", "a2", T/"smoke_test.py"], capture_output=True, text=True, env=env, cwd=X)
results["analysis_smoke_on_snapshot"] = r.returncode
rc, rec, r = ex("--timeout", "2", "-c", "import time; time.sleep(60)")
results["timeout_recorded"] = (rc != 0, (rec or {}).get("exit_code"))
for k, want in [("direct_train_refused", True), ("fit", 0), ("smoke", 0), ("r1", 0), ("r2", 0), ("r3_torch", 0), ("torch_progress", True),
                ("rounds", [1, 2, 3]), ("stage6_failures", ["no stop condition holds yet (success, two rounds without improvement, or max_rounds)"]),
                ("tampered_checkpoint_refused", (1, True, False)), ("eval", (0, "ok", None)), ("nb", 0), ("stage8_failures", []),
                ("timeout_recorded", (True, -15)), ("analysis_smoke_on_snapshot", 0)]:
    got = results.get(k)
    expect(f"e2e {k}", tuple(got) if isinstance(got, tuple) else got, want)

print("== backtest: the saved model uses the window the backtest scored (DECISIONS 164)")
LT = REPO/"skills/model-training/scripts"
B = Path(tempfile.mkdtemp(prefix="vds-bt-", dir=WORK))
for d in ("logs", "src", "data/raw"): (B/d).mkdir(parents=True)
shutil.copy(REPO/"templates/workflow_state.json", B/"logs/workflow_state.json")
subprocess.run(["python3", str(REPO/"scripts/state.py"), "--project", str(B), "new-flow", "--entry", "A", "--flow", "a1"], capture_output=True)
def bstage(s_):
    d = json.loads((B/"logs/workflow_state.json").read_text()); d["flows"]["a1"].update(stage=s_, route="timeseries")
    d["flows"]["a1"].setdefault("history", []).append({"stage": s_, "entered_at": "1970-01-01T00:00:00+00:00"})
    (B/"logs/workflow_state.json").write_text(json.dumps(d))
def brun(*a):
    r = subprocess.run([DPY, str(REPO/"scripts/run.py"), "--project", str(B), "--flow", "a1", *map(str, a)], capture_output=True, text=True, env=env, cwd=B)
    return r.returncode, r
bb = {"goal": "g", "task_type": "forecast", "target": "y", "metric": "mae", "direction": "min", "success_threshold": 0.1,
      "constraints": "none", "max_rounds": 10, "time_column": "t"}
(B/"task_brief.md").write_text("<!-- vds-brief:begin -->\n```json\n" + json.dumps(bb) + "\n```\n<!-- vds-brief:end -->\n")
(WORK/"bt.csv").write_text("t,y\n" + "".join(f"2020-01-{1 + i // 24:02d}T{i % 24:02d}:00,{i}\n" for i in range(120)))
subprocess.run([DPY, str(REPO/"skills/data-access/scripts/snapshot.py"), "--project", str(B), "--name", "s", "--source-type", "csv",
                "--location", str(WORK/"bt.csv")], capture_output=True, text=True, env=env, cwd=B)
bstage("4")
subprocess.run([DPY, str(REPO/"skills/model-training/scripts/split_time.py"), "--project", str(B), "--flow", "a1", "--snapshot", "data/raw/s.parquet",
                "--time-col", "t", "--test-periods", "10", "--keep-duplicates"], capture_output=True, text=True, env=env, cwd=B)
(B/"src/pipeline.py").write_text("""import argparse, pandas as pd
ap = argparse.ArgumentParser(); ap.add_argument("mode"); ap.add_argument("--input"); ap.add_argument("--out"); ap.add_argument("--state-dir"); a = ap.parse_args()
df = pd.read_parquet(a.input); out = pd.DataFrame({"k": range(len(df))})
if "y" in df.columns: out["y"] = df["y"].to_numpy()
out.to_parquet(a.out, index=False)
""")
(B/"src/predict.py").write_text("""import argparse, sys, joblib, pandas as pd
sys.path.insert(0, \"""" + str(REPO/"skills/model-training/scripts") + """\")
ap = argparse.ArgumentParser(); ap.add_argument("--input"); ap.add_argument("--output"); ap.add_argument("--model"); ap.add_argument("--state-dir"); a = ap.parse_args()
m = joblib.load(a.model); X = pd.read_parquet(a.input); X["k"] = range(len(X))
pd.DataFrame({"prediction": m["model"].predict(X[m["features"]])}).to_parquet(a.output, index=False)
""")
bstage("5")
bt = {"fit": brun("src/pipeline.py", "fit", "--input", "data/interim/a1/train.parquet", "--out", "{run_dir}/features.parquet", "--state-dir", "checkpoints/a1/pipeline")[0],
      "smoke": brun(LT/"smoke_test.py", "--flow", "a1")[0]}
bstage("6")
BT = LT/"backtest.py"
bt["r1"] = brun(BT, "--flow", "a1", "--round", "1", "--model", "naive", "--change", "naive", "--horizon", "5", "--folds", "3")[0]
bt["r2"] = brun(BT, "--flow", "a1", "--round", "2", "--model", "mean", "--change", "mean expanding", "--horizon", "5", "--folds", "3")[0]
bt["r3"] = brun(BT, "--flow", "a1", "--round", "3", "--model", "mean", "--change", "mean rolling", "--horizon", "5", "--folds", "3",
                "--window", "rolling", "--train-size", "10")[0]
probe = ("import sys, json, joblib, pandas as pd\nsys.path.insert(0, %r)\ndev = pd.read_parquet('data/interim/a1/train.parquet')\n"
         "X = pd.DataFrame({'t': pd.date_range('2030-01-01', periods=3, freq='h')})\n"
         "out = {r: float(joblib.load(f'checkpoints/a1/round_0{r}/model.joblib')['model'].predict(X)[0]) for r in (2, 3)}\n"
         "out['want_expanding'] = float(dev['y'].mean()); out['want_rolling'] = float(dev.sort_values('t')['y'].tail(10).mean())\n"
         "print(json.dumps(out))\n") % str(LT)
(B/"src/bt_probe.py").write_text(probe)
rc, r = brun("src/bt_probe.py")
got = json.loads(r.stdout.strip().splitlines()[-2]) if rc == 0 else {}
expect("backtest setup: fit, smoke, naive, mean expanding, mean rolling", tuple(bt.values()), (0, 0, 0, 0, 0))
expect("expanding round's model forecasts the mean of the whole development set", round(got.get("2", -1), 6), round(got.get("want_expanding", -2), 6))
expect("rolling round's model forecasts the mean of the last --train-size rows, as its folds did", round(got.get("3", -1), 6), round(got.get("want_rolling", -2), 6))

print("== library probes in the executor sandbox, without an agent (DECISIONS 155)")
# The sandbox cannot read or write /private/tmp (DECISIONS 149); each library below must still work with
# TMPDIR, MPLCONFIGDIR and IPYTHONDIR in $VDS_RUN_DIR/.tmp. Fine-tuning goes through the plugin's own scripts.
L = Path(tempfile.mkdtemp(prefix="vds-lib-", dir=WORK))
for d in ("logs", "src", "notebooks", "data/raw"): (L/d).mkdir(parents=True)
shutil.copy(REPO/"templates/workflow_state.json", L/"logs/workflow_state.json")
subprocess.run(["python3", str(REPO/"scripts/state.py"), "--project", str(L), "new-flow", "--entry", "A", "--flow", "a1"], capture_output=True)
def lstage(s_):
    d = json.loads((L/"logs/workflow_state.json").read_text()); d["flows"]["a1"].update(stage=s_, route="text")
    d["flows"]["a1"].setdefault("history", []).append({"stage": s_, "entered_at": "1970-01-01T00:00:00+00:00"})
    (L/"logs/workflow_state.json").write_text(json.dumps(d))
def lrun(*a):
    r = subprocess.run([DPY, str(REPO/"scripts/run.py"), "--project", str(L), "--flow", "a1", *map(str, a)], capture_output=True, text=True, env=env, cwd=L)
    recs = [json.loads(l) for l in (L/"logs/runs.jsonl").read_text().splitlines()] if (L/"logs/runs.jsonl").exists() else []
    tail = (r.stderr.strip().splitlines() or [""])[-1][:200]
    return (recs[-1].get("exit_code") if recs else None), tail, r
lb = {"goal": "g", "task_type": "binary", "target": "y", "positive_class": "pos", "metric": "accuracy", "direction": "max",
      "success_threshold": 0.99, "constraints": "none", "max_rounds": 10}
(L/"task_brief.md").write_text("<!-- vds-brief:begin -->\n```json\n" + json.dumps(lb) + "\n```\n<!-- vds-brief:end -->\n")
words = {"pos": ["good", "great", "fine", "nice"], "neg": ["bad", "poor", "awful", "dull"]}
rows = ["text,y"] + [f"{words[c][i % 4]} movie number {i} {words[c][(i // 4) % 4]},{c}" for i in range(80) for c in ("pos", "neg")]
(WORK/"lib.csv").write_text("\n".join(rows) + "\n")
subprocess.run([DPY, str(REPO/"skills/data-access/scripts/snapshot.py"), "--project", str(L), "--name", "s", "--source-type", "csv",
                "--location", str(WORK/"lib.csv")], capture_output=True, text=True, env=env, cwd=L)
lstage("4")
subprocess.run([DPY, str(REPO/"skills/model-training/scripts/split.py"), "--project", str(L), "--flow", "a1", "--snapshot", "data/raw/s.parquet",
                "--keep-duplicates"], capture_output=True, text=True, env=env, cwd=L)
(L/"src/pipeline.py").write_text("""import argparse, pandas as pd
ap = argparse.ArgumentParser(); ap.add_argument("mode"); ap.add_argument("--input"); ap.add_argument("--out"); ap.add_argument("--state-dir"); a = ap.parse_args()
df = pd.read_parquet(a.input); df[[c for c in ("text", "y") if c in df.columns]].to_parquet(a.out, index=False)
""")
(L/"src/predict.py").write_text("""import argparse, sys, joblib, pandas as pd
sys.path.insert(0, \"""" + str(REPO/"skills/model-training/scripts") + """\")
ap = argparse.ArgumentParser(); ap.add_argument("--input"); ap.add_argument("--output"); ap.add_argument("--model"); ap.add_argument("--state-dir"); a = ap.parse_args()
m = joblib.load(a.model); X = pd.read_parquet(a.input)[m["features"]]
pd.DataFrame({"prediction": m["model"].predict(X)}).to_parquet(a.output, index=False)
""")
lstage("5")
LT = REPO/"skills/model-training/scripts"
lib = {"fit": lrun("src/pipeline.py", "fit", "--input", "data/interim/a1/train.parquet", "--out", "{run_dir}/features.parquet", "--state-dir", "checkpoints/a1/pipeline"),
       "smoke": lrun(LT/"smoke_test.py", "--flow", "a1")}
lstage("6")
lib["round1_dummy"] = lrun(LT/"train.py", "--flow", "a1", "--round", "1", "--model", "dummy", "--change", "baseline")
(L/"experiments/a1/ft_torch.yaml").write_text("modality: text\nmodel: google/bert_uncased_L-2_H-128_A-2\nmax_length: 16\nepochs: 1\nbatch_size: 16\nfreeze_backbone_epochs: 0\n")
lib["transformers_finetune"] = lrun(LT/"finetune_torch.py", "--flow", "a1", "--round", "2", "--config", "experiments/a1/ft_torch.yaml", "--change", "bert")
(L/"experiments/a1/ft_tf.yaml").write_text("modality: text\nmodel: bert_tiny_en_uncased\nmax_length: 16\nepochs: 1\nbatch_size: 16\nfreeze_backbone_epochs: 0\n")
lib["kerashub_finetune"] = lrun(LT/"finetune_tf.py", "--flow", "a1", "--round", "3", "--config", "experiments/a1/ft_tf.yaml", "--change", "kerashub")
probes = {
    "torch_mps": "import torch\nfrom torch.utils.data import DataLoader, TensorDataset\nif __name__ == '__main__':\n    assert torch.backends.mps.is_available()\n"
                 "    ds = TensorDataset(torch.randn(256, 8), torch.randn(256, 1))\n    m = torch.nn.Linear(8, 1).to('mps'); o = torch.optim.SGD(m.parameters(), 0.1)\n"
                 "    for x, y in DataLoader(ds, batch_size=32, num_workers=2):  # workers share tensors through torch_shm_manager's socket\n"
                 "        o.zero_grad(); l = ((m(x.to('mps')) - y.to('mps')) ** 2).mean(); l.backward(); o.step()\n    print(float(l))\n",
    "tensorflow": "import numpy as np, tensorflow as tf, keras\nprint(tf.config.list_physical_devices('GPU'))\n"
                  "with tf.device('/CPU:0'):\n    m = keras.Sequential([keras.Input((8,)), keras.layers.Dense(1)]); m.compile('sgd', 'mse')\n"
                  "    m.fit(np.random.rand(256, 8), np.random.rand(256, 1), epochs=1, verbose=0)\n",
    "joblib_parallel": "import numpy as np, multiprocessing as mp\nfrom joblib import Parallel, delayed\nfrom sklearn.ensemble import RandomForestClassifier\n"
                       "if __name__ == '__main__':\n"
                       "    big = np.random.rand(400_000)  # over max_nbytes, so loky memmaps it into the temp folder\n"
                       "    print(sum(Parallel(n_jobs=2)(delayed(np.sum)(big) for _ in range(4))))\n"
                       "    RandomForestClassifier(n_estimators=8, n_jobs=2).fit(np.random.rand(200, 4), np.random.randint(0, 2, 200))\n"
                       "    with mp.get_context('spawn').Pool(2) as p: print(p.map(abs, [-1, -2]))\n"
                       "    with mp.Manager() as m: print(m.list([1]))  # a Unix socket under TMPDIR\n",
    "matplotlib": "import os, matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nfrom matplotlib import font_manager\n"
                  "font_manager.findfont('DejaVu Sans'); plt.plot([1, 2]); plt.title('x'); plt.savefig(os.path.join(os.environ['VDS_RUN_DIR'], 'p.png'))\n",
}
for name, code in probes.items():
    (L/f"src/probe_{name}.py").write_text(code)
    lib[name] = lrun("--timeout", "600", f"src/probe_{name}.py")
(L/"notebooks/probe.py").write_text("# %%\nimport matplotlib.pyplot as plt\nplt.plot([1, 2, 3])\nplt.show()\n# %%\n%timeit -n 1 -r 1 sum(range(10))\nprint('nb ok')\n")
lib["notebook"] = lrun("notebooks/probe.py")
for k, (rc, tail, r) in lib.items():
    expect(f"library probe {k}" + ("" if rc == 0 else f": {tail}"), (rc, "/private/tmp" in r.stderr or "'/tmp" in r.stderr), (0, False))

print("FAILURES:", fails)
if not fails and not args.keep and not args.work:
    shutil.rmtree(WORK, ignore_errors=True)
sys.exit(1 if fails else 0)
