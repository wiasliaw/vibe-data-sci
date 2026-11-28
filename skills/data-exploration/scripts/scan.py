#!/usr/bin/env python3
"""Exploration mode, step B2: split three ways, then scan only the scan set for candidate patterns.

`split`: before anything else, the snapshot is cut into a scan set, a
replication set and a confirmation set (default 40/30/30 percent, by group
when the scope names a group column). The confirmation set is sealed like a
test set: data/holdout/<flow>/confirm.parquet (0444), never read in entry B;
an entry A flow picked in B3 uses it as its test set (split.py --from-parent,
SPEC 6, DECISIONS 35).

`scan`: reads only data/interim/<flow>/scan.parquet and tests, against the
outcome from scope_brief.md:
  association      each numeric column: Spearman correlation
  group_difference each level of each categorical column (<= 30 levels): mean vs the rest, Welch t-test, Cohen's d
  trend_break      with a time column: the strongest shift in the weekly mean, before vs after
  segment          each categorical level x the top decile of each numeric column: the
                   interaction term of y ~ level + top + level*top (finds narrow anomalies
                   that are more than the two main effects)
Every p-value of the whole scan goes through Benjamini-Hochberg; a candidate
needs q < 0.05 and an effect of at least |r| 0.1 or |d| 0.2. So many cuts do
not produce chance findings by default (SPEC 6 risk 1). Candidates go to
reports/<flow>/candidates.json with a definition that replicate.py recomputes.

Usage:
  scan.py split --flow ID --snapshot data/raw/NAME.parquet [--fractions 0.4,0.3,0.3] [--seed 0] [--dedupe | --keep-duplicates]
  scan.py scan  --flow ID [--max-candidates 40]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
sys.path.insert(0, str(PLUGIN_ROOT / "skills/model-training/scripts"))
import state  # noqa: E402
import split as msplit  # noqa: E402

Q_MAX = 0.05
MIN_R = 0.1
MIN_D = 0.2
MAX_LEVELS = 30
MIN_SEGMENT = 30


def scope(project: Path, flow: str) -> dict:
    s = state.read_block(project / f"scope_brief_{flow}.md", "vds-scope") or state.read_block(project / "scope_brief.md", "vds-scope")
    if not s or not s.get("outcome") or "TO FILL" in str(s.get("outcome")):
        raise msplit.Refused("scope_brief.md has no machine-readable outcome; finish B1 first")
    return s


def require_stage(project: Path, flow_id: str) -> dict:
    flow = state.get_flow(state.load_state(project), flow_id)
    if flow["entry"] != "B" or flow["stage"] != "B2":
        raise msplit.Refused(f"flow {flow_id} is not an entry B flow in B2")
    return flow


def do_split(a, project: Path) -> dict:
    import numpy as np
    import pandas as pd
    require_stage(project, a.flow)
    sc = scope(project, a.flow)
    hold = project / "data/holdout" / a.flow
    if (hold / "confirm.parquet").exists():
        raise msplit.Refused("this flow already has a sealed confirmation set; the split happens once")
    snap = (project / a.snapshot).resolve()
    if (project / "data/raw").resolve() not in snap.parents:
        raise msplit.Refused("--snapshot must be a file in data/raw/ made by snapshot.py")
    df = pd.read_parquet(snap)
    dups = int(df.duplicated().sum())
    if dups and not (a.dedupe or a.keep_duplicates):
        raise msplit.Refused(f"{dups} exact duplicate rows; pass --dedupe or --keep-duplicates")
    if a.dedupe:
        df = df.drop_duplicates().reset_index(drop=True)
    fr = [float(x) for x in a.fractions.split(",")]
    if len(fr) != 3 or abs(sum(fr) - 1) > 1e-6:
        raise msplit.Refused("--fractions needs three numbers that add up to 1")
    rng = np.random.default_rng(a.seed)
    g = sc.get("group_column")
    if g:
        keys = df[g].astype("string").fillna("<NA>")
        uniq = keys.unique().to_numpy()
        rng.shuffle(uniq)
        cut1, cut2 = int(len(uniq) * fr[0]), int(len(uniq) * (fr[0] + fr[1]))
        part = {k: (0 if i < cut1 else 1 if i < cut2 else 2) for i, k in enumerate(uniq)}
        lab = keys.map(part).to_numpy()
    else:
        lab = rng.choice(3, size=len(df), p=fr)
    sets = {n: df[lab == i].reset_index(drop=True) for i, n in enumerate(("scan", "replicate", "confirm"))}
    shas = {}
    for n in ("scan", "replicate"):
        shas[n] = msplit.write_ro(sets[n], project / "data/interim" / a.flow / f"{n}.parquet")
    shas["confirm"] = msplit.write_ro(sets["confirm"], hold / "confirm.parquet")
    rec = {"flow": a.flow, "method": "group" if g else "random", "group": g, "seed": a.seed, "fractions": fr,
           "rows": {n: int(len(v)) for n, v in sets.items()}, "dedupe": bool(a.dedupe), "duplicates_in_source": dups,
           "source": {"file": str(snap.relative_to(project)), "sha256": msplit.sha256(snap)},
           "scan_sha256": shas["scan"], "replicate_sha256": shas["replicate"], "confirm_sha256": shas["confirm"],
           "confirm_file": f"data/holdout/{a.flow}/confirm.parquet",
           "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    msplit.write_json_ro(rec, hold / "exploration_split.json")
    msplit.write_json_ro(rec, project / "experiments" / a.flow / "exploration_split.json")
    return rec


# ---------------------------------------------------------------- statistics (shared with replicate.py)

def outcome_values(df, outcome):
    import pandas as pd
    y = df[outcome]
    if not pd.api.types.is_numeric_dtype(y):
        top = y.value_counts().index[0]
        return (y != top).astype(float).to_numpy()
    return y.astype(float).to_numpy()


def cohen_d(a, b):
    import numpy as np
    if len(a) < 2 or len(b) < 2:
        return 0.0
    s = np.sqrt(((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2))
    return float((a.mean() - b.mean()) / s) if s > 0 else 0.0


def welch_p(a, b):
    from scipy import stats
    if len(a) < 2 or len(b) < 2:
        return 1.0
    return float(stats.ttest_ind(a, b, equal_var=False).pvalue)


def evaluate(defn: dict, df, outcome: str) -> dict:
    """Effect, p-value and n for one candidate definition on a data set."""
    import numpy as np
    import pandas as pd
    from scipy import stats
    y = outcome_values(df, outcome)
    k = defn["kind"]
    if k == "association":
        x = pd.to_numeric(df[defn["column"]], errors="coerce").to_numpy()
        m = ~(np.isnan(x) | np.isnan(y))
        r, p = stats.spearmanr(x[m], y[m])
        return {"effect": float(r), "p": float(p), "n": int(m.sum())}
    if k == "group_difference":
        mask = (df[defn["column"]].astype(str) == defn["level"]).to_numpy()
        return {"effect": cohen_d(y[mask], y[~mask]), "p": welch_p(y[mask], y[~mask]), "n": int(mask.sum())}
    if k == "segment":
        # Interaction, not a cell mean: y ~ level + top + level*top. A segment counts only when it is
        # more than the level's effect plus the top decile's effect (otherwise every level crossed with a
        # strong numeric effect would look like a finding).
        x = pd.to_numeric(df[defn["num"]], errors="coerce").to_numpy()
        lv = (df[defn["cat"]].astype(str) == defn["level"]).to_numpy().astype(float)
        top = (x >= defn["threshold"]).astype(float)
        ok = ~np.isnan(y)
        X = np.column_stack([np.ones(ok.sum()), lv[ok], top[ok], (lv * top)[ok]])
        yy = y[ok]
        n_cell = int(((lv * top)[ok]).sum())
        if n_cell < 2:
            return {"effect": 0.0, "p": 1.0, "n": n_cell}
        with np.errstate(all="ignore"):  # numpy's Accelerate matmul on macOS raises spurious warnings here
            beta, *_ = np.linalg.lstsq(X, yy, rcond=None)
            resid = yy - X @ beta
            dof = max(len(yy) - 4, 1)
            s2 = float(resid @ resid) / dof
            cov = s2 * np.linalg.pinv(X.T @ X)
        se = float(np.sqrt(max(cov[3, 3], 1e-300)))
        tstat = float(beta[3]) / se
        p = float(2 * stats.t.sf(abs(tstat), dof))
        sd = float(np.std(yy)) or 1.0
        return {"effect": float(beta[3]) / sd, "p": p, "n": n_cell}
    if k == "trend_break":
        t = pd.to_datetime(df[defn["time_column"]])
        mask = (t >= pd.Timestamp(defn["date"])).to_numpy()
        return {"effect": cohen_d(y[mask], y[~mask]), "p": welch_p(y[mask], y[~mask]), "n": int(mask.sum())}
    raise ValueError(k)


def bh(ps):
    import numpy as np
    ps = np.asarray(ps, dtype=float)
    n = len(ps)
    order = np.argsort(ps)
    q = np.empty(n)
    prev = 1.0
    for rank, i in reversed(list(enumerate(order, start=1))):
        prev = min(prev, ps[i] * n / rank)
        q[i] = prev
    return q


def describe(defn: dict, res: dict, outcome: str) -> str:
    k, e = defn["kind"], res["effect"]
    if k == "association":
        return f"`{defn['column']}` and `{outcome}` have rank correlation {e:+.2f}"
    if k == "group_difference":
        return f"`{defn['column']}` = {defn['level']} has a {'higher' if e > 0 else 'lower'} mean `{outcome}` (Cohen's d {e:+.2f})"
    if k == "segment":
        return f"when `{defn['cat']}` = {defn['level']} and `{defn['num']}` ≥ {defn['threshold']:.4g}, `{outcome}` is {'higher' if e > 0 else 'lower'} than the sum of the two separate effects (interaction {e:+.2f} standard deviations, {res['n']} rows)"
    return f"the mean of `{outcome}` {'rises' if e > 0 else 'falls'} from before to after {defn['date']} (d {e:+.2f})"


def do_scan(a, project: Path) -> dict:
    import numpy as np
    import pandas as pd
    require_stage(project, a.flow)
    sc = scope(project, a.flow)
    path = project / "data/interim" / a.flow / "scan.parquet"
    if not path.exists():
        raise msplit.Refused("run `scan.py split` first")
    df = pd.read_parquet(path)
    outcome, tcol = sc["outcome"], sc.get("time_column")
    skip = set(sc.get("exclude_columns") or []) | {outcome, sc.get("group_column")} - {None}
    nums = [c for c in df.columns if c not in skip and c != tcol and pd.api.types.is_numeric_dtype(df[c]) and df[c].nunique() > 10]
    cats = [c for c in df.columns if c not in skip and c != tcol and c not in nums and 1 < df[c].nunique() <= MAX_LEVELS]
    tests = []
    for c in nums:
        tests.append({"kind": "association", "column": c})
    for c in cats:
        for lv in df[c].astype(str).value_counts().index:
            tests.append({"kind": "group_difference", "column": c, "level": str(lv)})
    for c in cats:
        for lv in df[c].astype(str).value_counts().index:
            for n in nums:
                thr = float(pd.to_numeric(df[n], errors="coerce").quantile(0.9))
                tests.append({"kind": "segment", "cat": c, "level": str(lv), "num": n, "threshold": thr})
    if tcol and tcol in df.columns:
        t = pd.to_datetime(df[tcol])
        y = outcome_values(df, outcome)
        weekly = pd.Series(y, index=t).resample("W").mean().dropna()
        best, best_date = 0.0, None
        lo, hi = int(len(weekly) * 0.1), int(len(weekly) * 0.9)
        for i in range(lo, hi):
            before, after = weekly.iloc[:i].to_numpy(), weekly.iloc[i:].to_numpy()
            stat = abs(after.mean() - before.mean()) / np.sqrt(before.var(ddof=1) / len(before) + after.var(ddof=1) / len(after))
            if stat > best:
                best, best_date = stat, weekly.index[i - 1] + pd.Timedelta(days=1)
        if best_date is not None:
            tests.append({"kind": "trend_break", "time_column": tcol, "date": str(best_date.date())})
    results = [evaluate(d, df, outcome) for d in tests]
    q = bh([r["p"] for r in results])
    cands = []
    for d, r, qq in zip(tests, results, q):
        big = abs(r["effect"]) >= (MIN_R if d["kind"] == "association" else MIN_D)
        enough = d["kind"] != "segment" or r["n"] >= MIN_SEGMENT
        if qq < Q_MAX and big and enough:
            cands.append({"definition": d, "scan": {**r, "q": float(qq)}, "description": describe(d, r, outcome)})
    cands.sort(key=lambda c: (c["scan"]["q"], -abs(c["scan"]["effect"])))
    cands = cands[:a.max_candidates]
    for i, c in enumerate(cands, 1):
        c["id"] = f"F{i:02d}"
    out = {"flow": a.flow, "outcome": outcome, "tests": len(tests), "candidates": cands, "q_max": Q_MAX,
           "rows_scanned": int(len(df)), "set": "scan", "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    rp = project / "reports" / a.flow
    rp.mkdir(parents=True, exist_ok=True)
    (rp / "candidates.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return {"tests": len(tests), "candidates": [f"{c['id']} {c['description']} (q={c['scan']['q']:.2g})" for c in cands],
            "file": f"reports/{a.flow}/candidates.json"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Exploration B2: three-way split, then scan the scan set only.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("split")
    s.add_argument("--flow", required=True)
    s.add_argument("--snapshot", required=True)
    s.add_argument("--fractions", default="0.4,0.3,0.3")
    s.add_argument("--seed", type=int, default=0)
    g = s.add_mutually_exclusive_group()
    g.add_argument("--dedupe", action="store_true")
    g.add_argument("--keep-duplicates", action="store_true")
    s.add_argument("--project")
    s = sub.add_parser("scan")
    s.add_argument("--flow", required=True)
    s.add_argument("--max-candidates", type=int, default=40)
    s.add_argument("--project")
    a = ap.parse_args()
    project = Path(a.project).resolve() if a.project else state.find_project()
    try:
        out = do_split(a, project) if a.cmd == "split" else do_scan(a, project)
    except (msplit.Refused, state.StateError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
