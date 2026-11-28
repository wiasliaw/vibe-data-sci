#!/usr/bin/env python3
"""Exploration mode, step B2: recompute each candidate on the replication set; keep only what replicates.

Reads reports/<flow>/candidates.json (from scan.py) and only
data/interim/<flow>/replicate.parquet; never the confirmation set. Each
candidate's definition (the same column, level, threshold or date) is evaluated
again. It replicates when, on the replication set:
  - the effect has the same sign,
  - the effect is at least half of the scan effect, and
  - the Benjamini-Hochberg q over all candidates is below 0.05.
Candidates that do not replicate are kept only in findings.json `dropped`, with
the reason; they never reach the findings list (SPEC 6 risk 1).

Writes reports/<flow>/findings.json and drafts reports/<flow>/findings.md from
templates/findings.md; the decision value of each finding is left as [TO FILL]
for the agent and the finding-reviewer.

Usage: replicate.py --flow ID [--project DIR]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scan  # noqa: E402

state = scan.state


def run(a, project: Path) -> dict:
    import pandas as pd
    scan.require_stage(project, a.flow)
    sc = scan.scope(project, a.flow)
    cp = project / "reports" / a.flow / "candidates.json"
    if not cp.exists():
        raise scan.msplit.Refused("run `scan.py scan` first")
    cands = json.loads(cp.read_text())["candidates"]
    rep = pd.read_parquet(project / "data/interim" / a.flow / "replicate.parquet")
    res = [scan.evaluate(c["definition"], rep, sc["outcome"]) for c in cands]
    q = scan.bh([r["p"] for r in res]) if res else []
    kept, dropped = [], []
    for c, r, qq in zip(cands, res, q):
        e0, e1 = c["scan"]["effect"], r["effect"]
        reasons = []
        if (e0 > 0) != (e1 > 0):
            reasons.append("the effect changed sign")
        if abs(e1) < 0.5 * abs(e0):
            reasons.append(f"the effect shrank from {e0:+.3f} to {e1:+.3f}")
        if qq >= scan.Q_MAX:
            reasons.append(f"q = {qq:.3g} on the replication set")
        rec = {**c, "replicate": {**r, "q": float(qq)}}
        (dropped if reasons else kept).append(rec | ({"dropped_because": reasons} if reasons else {}))
    out = {"flow": a.flow, "outcome": sc["outcome"], "replicated": kept, "dropped": dropped,
           "rows_replication_set": int(len(rep)), "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    rp = project / "reports" / a.flow
    (rp / "findings.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    tpl = (scan.PLUGIN_ROOT / "templates/findings.md").read_text(encoding="utf-8")
    rows = ["| ID | Kind | Finding | Scan set effect (q) | Replication set effect (q) | Confidence |", "|---|---|---|---|---|---|"]
    for k in kept:
        e = abs(k["replicate"]["effect"])
        trust = "high" if k["replicate"]["q"] < 0.001 and e >= abs(k["scan"]["effect"]) * 0.8 else "medium"
        rows.append(f"| {k['id']} | {k['definition']['kind']} | {k['description']} | {k['scan']['effect']:+.3f} ({k['scan']['q']:.2g}) | "
                    f"{k['replicate']['effect']:+.3f} ({k['replicate']['q']:.2g}) | {trust} |")
    if not kept:
        rows.append("| - | - | No finding replicated on the replication set | - | - | - |")
    value = "\n".join(f"- {k['id']}: [TO FILL] what decision this changes; whether it is a known fact or an artifact of how the data was produced." for k in kept) or "No finding to list."
    summary = (f"The scan ran {json.loads(cp.read_text())['tests']} tests on the scan set, with the false discovery rate controlled by Benjamini-Hochberg (q < {scan.Q_MAX}), "
               f"which gave {len(cands)} candidates; on the replication set ({len(rep)} rows) {len(kept)} replicated and {len(dropped)} were dropped (reasons in `dropped` of `findings.json`). "
               "The confirmation set was not read.")
    (rp / "findings.md").write_text(tpl.replace("{{findings_table}}", "\n".join(rows)).replace("{{decision_value}}", value)
                                    .replace("{{scan_summary}}", summary), encoding="utf-8")
    return {"replicated": [f"{k['id']} {k['description']}" for k in kept], "dropped": [f"{d['id']}: {'; '.join(d['dropped_because'])}" for d in dropped],
            "report": f"reports/{a.flow}/findings.md"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Recompute exploration candidates on the replication set.")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--project")
    a = ap.parse_args()
    project = Path(a.project).resolve() if a.project else state.find_project()
    try:
        out = run(a, project)
    except (scan.msplit.Refused, state.StateError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
