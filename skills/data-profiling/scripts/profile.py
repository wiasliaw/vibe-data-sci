#!/usr/bin/env python3
"""Profile a tabular dataset and draft the profile report with its suspicion list.

Computes per column: type, missing values, distinct values, distribution,
outliers (beyond 3 IQR), format variants that collapse to one value after
trimming and lower-casing, numbers stored as text, dates stored as text, and
id-like columns. For the whole table: exact duplicate rows. With --target:
class balance, and each feature's relation to the target (single-feature ROC
AUC for a binary target, |Spearman| for a numeric target, Cramér's V for a
categorical feature), flagging any feature that predicts the target almost
perfectly as a possible leak.

Writes:
  reports/profile_<name>.json   every number above, plus the suspicion list
  reports/profile_<name>.md     the report from templates/profile_report.md;
                                sections marked [TO FILL] are for the data-profiler
                                agent to fill: what a row is, what each column means

Usage: profile.py --input FILE [--name NAME] [--target COL] [--max-rows N] [--project DIR]
FILE is a Parquet snapshot (normally data/raw/<name>.parquet) or a CSV.
Prints a short JSON summary. Exit 1 with {"error": ...} on failure.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
TODO = "[TO FILL]"
OUTLIER_IQR = 3.0      # long tail: reported once for all such columns
EXTREME_IQR = 10.0     # likely entry errors: one suspicion per column
LEAK_AUC = 0.97
LEAK_CORR = 0.97
LEAK_CRAMER = 0.97
MIN_CLASS_SHARE = 0.20
TEXT_PARSE_SHARE = 0.9


def norm_variant(v: str) -> str:
    return re.sub(r"[\s.,;:!]+$", "", str(v).strip()).casefold()


def as_number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype("string").str.replace(",", "", regex=False).str.strip(), errors="coerce")


def auc(x: np.ndarray, y: np.ndarray) -> float | None:
    """Rank-based ROC AUC of feature x for binary y (0/1). None when undefined."""
    m = ~np.isnan(x)
    x, y = x[m], y[m]
    n1 = int(y.sum())
    n0 = len(y) - n1
    if n1 == 0 or n0 == 0:
        return None
    ranks = pd.Series(x).rank().to_numpy()
    return float((ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def cramers_v(a: pd.Series, b: pd.Series) -> float | None:
    t = pd.crosstab(a, b)
    if t.shape[0] < 2 or t.shape[1] < 2:
        return None
    n = t.to_numpy().sum()
    exp = np.outer(t.sum(axis=1), t.sum(axis=0)) / n
    chi2 = ((t.to_numpy() - exp) ** 2 / np.where(exp == 0, 1, exp)).sum()
    return float(math.sqrt(chi2 / n / (min(t.shape) - 1)))


def profile(df: pd.DataFrame, target: str | None) -> dict:
    n = len(df)
    cols = {}
    sus: list[dict] = []

    def flag(kind, column, evidence, suggestion):
        sus.append({"id": f"S{len(sus) + 1:02d}", "kind": kind, "column": column, "evidence": evidence, "suggestion": suggestion})

    long_tail: list[str] = []
    dup = int(df.duplicated().sum())
    if dup:
        flag("duplicate_rows", None, f"{dup} rows are exact copies of other rows ({dup / n:.1%} of all rows)",
             "check whether this is a repeated export; decide on deduplication before the test set is split, or the same record ends up in both the training set and the test set")
    for c in df.columns:
        s = df[c]
        info: dict = {"dtype": str(s.dtype), "missing": int(s.isna().sum()), "missing_pct": round(float(s.isna().mean()) * 100, 2),
                      "distinct": int(s.nunique(dropna=True))}
        if info["missing"]:
            flag("missing", c, f"{info['missing']} missing values ({info['missing_pct']}%)", "decide whether to impute or drop; fit the imputation on the training set only")
        if info["distinct"] <= 1:
            flag("constant", c, "only one value", "remove before modeling")
        num = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        if num:
            x = s.astype(float)
            q = x.quantile([0, 0.01, 0.25, 0.5, 0.75, 0.99, 1]).to_dict()
            info["kind"] = "numeric"
            info["stats"] = {"mean": float(x.mean()), "std": float(x.std()), **{f"q{int(k * 100)}": float(v) for k, v in q.items()}}
            iqr = q[0.75] - q[0.25]
            if iqr > 0:
                lo, hi = q[0.25] - OUTLIER_IQR * iqr, q[0.75] + OUTLIER_IQR * iqr
                elo, ehi = q[0.25] - EXTREME_IQR * iqr, q[0.75] + EXTREME_IQR * iqr
                info["outliers"] = int(((x < lo) | (x > hi)).sum())
                ext = x[(x < elo) | (x > ehi)]
                info["extreme_outliers"] = int(len(ext))
                if len(ext):
                    flag("outliers", c, f"{len(ext)} values beyond {EXTREME_IQR:g} times the interquartile range (range {elo:.4g} to {ehi:.4g}), for example {', '.join(f'{v:.4g}' for v in ext.head(3))}",
                         "most likely entry or unit errors; after checking, correct them or set them to missing, and write the rule into the cleaning pipeline")
                elif info["outliers"]:
                    long_tail.append(f"`{c}` ({info['outliers']})")
            if info["distinct"] > 0.95 * n and pd.api.types.is_integer_dtype(s):
                info["kind"] = "id-like"
                flag("id_like", c, f"integer column with {info['distinct']} distinct values, close to the row count", "most likely an identifier; do not use it as a feature; if it marks a group, use it for a group split")
        else:
            st = s.dropna().astype(str)
            info["kind"] = "text" if st.str.len().mean() > 40 else "categorical"
            parsed = as_number(st)
            share = float(parsed.notna().mean()) if len(st) else 0.0
            if len(st) and share >= TEXT_PARSE_SHARE:
                info["kind"] = "numeric-as-text"
                flag("numeric_as_text", c, f"{share:.0%} of the values are numbers once the thousands separators are removed, but the column is stored as text, for example {st.iloc[0]!r}",
                     "convert it to a numeric column; write the conversion rule into the cleaning pipeline")
            elif len(st) and info["kind"] == "categorical":
                dates = pd.to_datetime(st.head(2000), errors="coerce", format="mixed")
                if dates.notna().mean() >= TEXT_PARSE_SHARE and parsed.notna().mean() < 0.5:
                    info["kind"] = "datetime-as-text"
                    flag("datetime_as_text", c, "most values parse as dates or times, but the column is stored as text", "convert it to datetime; with a time column, consider a time split")
                if info["distinct"] <= 200:
                    groups = st.groupby(st.map(norm_variant)).agg(lambda v: sorted(set(v)))
                    clash = {k: v for k, v in groups.items() if len(v) > 1}
                    if clash:
                        rows = int(st.map(norm_variant).isin(clash).sum())
                        ex = "; ".join(f"{' / '.join(repr(x) for x in v[:4])}" for v in list(clash.values())[:3])
                        info["format_variants"] = {k: v for k, v in list(clash.items())[:20]}
                        flag("format_inconsistent", c, f"{len(clash)} categories have spellings that differ in case, whitespace or punctuation, for example {ex}",
                             "unify the spelling (trim whitespace, unify case, remove trailing punctuation) before encoding")
                if info["distinct"] > 0.95 * len(st) and len(st) > 50:
                    info["kind"] = "id-like"
                    flag("id_like", c, f"text column that differs in almost every row ({info['distinct']} values)", "most likely an identifier or free text; do not use it directly as a categorical feature")
            info["top"] = {str(k): int(v) for k, v in st.value_counts().head(5).items()}
        cols[c] = info
    if long_tail:
        flag("long_tail", None, f"{len(long_tail)} numeric columns have values beyond {OUTLIER_IQR:g} times the interquartile range: " + ", ".join(long_tail),
             "most likely real values of a skewed distribution; when modeling, consider a log transform or a tree model")
    rel = {}
    if target:
        if target not in df.columns:
            raise ValueError(f"target {target!r} is not a column")
        y = df[target]
        ynum = pd.api.types.is_numeric_dtype(y) and y.nunique() > 10
        if not ynum:
            shares = y.value_counts(normalize=True)
            rel["class_shares"] = {str(k): round(float(v), 4) for k, v in shares.items()}
            if len(shares) > 1 and shares.min() < MIN_CLASS_SHARE:
                flag("class_imbalance", target, f"the smallest class is only {shares.min():.1%}", "stratify the split and the sampling; do not judge by accuracy alone")
        binary = not ynum and y.nunique() == 2
        yb = (y == y.value_counts().index[0]).to_numpy().astype(int) if binary else None
        for c in df.columns:
            if c == target:
                continue
            s = df[c]
            k = cols[c]["kind"]
            x = as_number(s) if k == "numeric-as-text" else s
            score, how = None, None
            if k in ("numeric", "numeric-as-text"):
                xv = x.astype(float).to_numpy()
                if binary:
                    a = auc(xv, yb)
                    if a is not None:
                        score, how = max(a, 1 - a), "single-feature AUC"
                elif ynum:
                    r = pd.Series(xv).corr(y.astype(float).reset_index(drop=True), method="spearman")
                    score, how = (abs(float(r)) if pd.notna(r) else None), "|Spearman|"
            elif k == "categorical":
                if ynum:
                    g = y.groupby(s.astype(str)).mean()
                    score, how = (float(g.std() / y.std()) if y.std() else None), "spread of target mean across categories / target std"
                else:
                    score, how = cramers_v(s.astype(str), y.astype(str)), "Cramér's V"
            if score is not None:
                rel[c] = {"score": round(score, 4), "measure": how}
                limit = {"single-feature AUC": LEAK_AUC, "|Spearman|": LEAK_CORR, "Cramér's V": LEAK_CRAMER}.get(how)
                if limit and score >= limit:
                    flag("possible_leak", c, f"this column alone predicts {target} almost perfectly ({how} = {score:.3f})",
                         "check whether it is known at prediction time; if it is derived from the target or produced only afterwards, it must be excluded")
    return {"rows": n, "columns": len(df.columns), "duplicate_rows": dup, "column_profiles": cols,
            "target": target, "target_relation": rel, "suspicions": sus}


def fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def render(p: dict, name: str, source: dict | None, sampled_from: int | None) -> str:
    tpl = (PLUGIN_ROOT / "templates/profile_report.md").read_text(encoding="utf-8")
    src = "no source record (file read directly)" if not source else (
        f"`{source.get('file')}`, from {source.get('source_type')} `{source.get('location')}`, "
        f"retrieved at {source.get('retrieved_at')}, {source.get('rows')} rows"
        + (f"; sampling: {source['sampling']['method']}, fraction {source['sampling']['fraction']}, population {source['sampling']['population_rows']} rows" if source.get("sampling") else ""))
    if sampled_from:
        src += f"; the statistics in this report come from a fixed-seed sample of {p['rows']} rows (of {sampled_from} rows in all)"
    col_rows = []
    for c, i in p["column_profiles"].items():
        if "stats" in i:
            s = i["stats"]
            summ = f"median {fmt(s['q50'])}, range {fmt(s['q0'])} to {fmt(s['q100'])}"
        else:
            summ = "most common: " + ", ".join(f"{k} ({v})" for k, v in list(i.get("top", {}).items())[:3])
        col_rows.append(f"| `{c}` | {i['kind']} | {i['missing']} ({i['missing_pct']}%) | {i['distinct']} | {summ} | {TODO} |")
    rel = p["target_relation"]
    rel_lines = []
    if p["target"]:
        if "class_shares" in rel:
            rel_lines.append("target class shares: " + ", ".join(f"{k} {v:.1%}" for k, v in rel["class_shares"].items()))
        ranked = sorted(((c, r) for c, r in rel.items() if c != "class_shares"), key=lambda t: -t[1]["score"])
        rel_lines += ["", "| Column | Relation | Measure |", "|---|---|---|"] + [f"| `{c}` | {r['score']} | {r['measure']} |" for c, r in ranked[:15]]
    else:
        rel_lines.append("No target column given.")
    sus_rows = [f"| {s['id']} | {s['kind']} | {('`' + s['column'] + '`') if s['column'] else 'whole table'} | {s['evidence']} | {s['suggestion']} |"
                for s in p["suspicions"]] or ["| - | - | - | the script found no suspicions | - |"]
    for k, v in {
        "{{name}}": name, "{{source}}": src, "{{rows}}": str(p["rows"]), "{{columns}}": str(p["columns"]),
        "{{duplicates}}": str(p["duplicate_rows"]), "{{column_table}}": "\n".join(col_rows),
        "{{target_section}}": "\n".join(rel_lines), "{{suspicion_table}}": "\n".join(sus_rows),
    }.items():
        tpl = tpl.replace(k, v)
    return tpl


def main() -> int:
    ap = argparse.ArgumentParser(description="Profile a dataset and draft the profile report with its suspicion list.")
    ap.add_argument("--input", required=True, help="Parquet snapshot or CSV")
    ap.add_argument("--name", help="report name (default: the input file stem)")
    ap.add_argument("--target", help="target column")
    ap.add_argument("--max-rows", type=int, default=1_000_000, help="profile a seeded sample above this many rows")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--project", default=".", help="project root (reports/ is written here)")
    a = ap.parse_args()
    try:
        inp = Path(a.input)
        df = pd.read_parquet(inp) if inp.suffix == ".parquet" else pd.read_csv(inp, low_memory=False)
        total = len(df)
        sampled = None
        if total > a.max_rows:
            df = df.sample(a.max_rows, random_state=a.seed)
            sampled = total
        name = a.name or inp.stem
        src_path = inp.with_name(inp.stem + ".source.json")
        source = json.loads(src_path.read_text()) if src_path.exists() else None
        p = profile(df, a.target)
        p.update({"name": name, "input": str(inp), "sampled_from": sampled, "source": source})
        rep = Path(a.project).resolve() / "reports"
        rep.mkdir(parents=True, exist_ok=True)
        (rep / f"profile_{name}.json").write_text(json.dumps(p, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (rep / f"profile_{name}.md").write_text(render(p, name, source, sampled), encoding="utf-8")
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps({"report": f"reports/profile_{name}.md", "data": f"reports/profile_{name}.json", "rows": p["rows"],
                      "columns": p["columns"], "suspicions": [f"{s['id']} {s['kind']} {s['column'] or ''}".strip() for s in p["suspicions"]],
                      "todo": "fill every [TO FILL] in the report: what a row is, and what each column means"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
