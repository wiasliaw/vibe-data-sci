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
                                sections marked （待填） are for the data-profiler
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
TODO = "（待填）"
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
        flag("duplicate_rows", None, f"{dup} 列與其他列完全相同（佔 {dup / n:.1%}）",
             "確認是否為重複匯出；去重要在切分測試集之前決定，否則同一筆資料會同時出現在訓練集與測試集")
    for c in df.columns:
        s = df[c]
        info: dict = {"dtype": str(s.dtype), "missing": int(s.isna().sum()), "missing_pct": round(float(s.isna().mean()) * 100, 2),
                      "distinct": int(s.nunique(dropna=True))}
        if info["missing"]:
            flag("missing", c, f"{info['missing']} 個缺失值（{info['missing_pct']}%）", "決定補值或刪除；補值只能用訓練集擬合")
        if info["distinct"] <= 1:
            flag("constant", c, "只有一個值", "建模前移除")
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
                    flag("outliers", c, f"{len(ext)} 個值超出四分位距 {EXTREME_IQR:g} 倍（範圍 {elo:.4g} 到 {ehi:.4g}），例如 {', '.join(f'{v:.4g}' for v in ext.head(3))}",
                         "多半是錄入或單位錯誤；確認後修正或設為缺失，規則寫進清洗管線")
                elif info["outliers"]:
                    long_tail.append(f"`{c}`（{info['outliers']} 個）")
            if info["distinct"] > 0.95 * n and pd.api.types.is_integer_dtype(s):
                info["kind"] = "id-like"
                flag("id_like", c, f"整數欄位有 {info['distinct']} 個不同值，接近列數", "多半是識別碼；不要當特徵，若代表群組則用於依群組切分")
        else:
            st = s.dropna().astype(str)
            info["kind"] = "text" if st.str.len().mean() > 40 else "categorical"
            parsed = as_number(st)
            share = float(parsed.notna().mean()) if len(st) else 0.0
            if len(st) and share >= TEXT_PARSE_SHARE:
                info["kind"] = "numeric-as-text"
                flag("numeric_as_text", c, f"{share:.0%} 的值去掉千分位逗號後是數字，但欄位存成文字，例如 {st.iloc[0]!r}",
                     "轉成數值欄位；轉換規則寫進清洗管線")
            elif len(st) and info["kind"] == "categorical":
                dates = pd.to_datetime(st.head(2000), errors="coerce", format="mixed")
                if dates.notna().mean() >= TEXT_PARSE_SHARE and parsed.notna().mean() < 0.5:
                    info["kind"] = "datetime-as-text"
                    flag("datetime_as_text", c, "多數值可以解析為日期時間，但存成文字", "轉成日期時間；有時間欄位時考慮依時間切分")
                if info["distinct"] <= 200:
                    groups = st.groupby(st.map(norm_variant)).agg(lambda v: sorted(set(v)))
                    clash = {k: v for k, v in groups.items() if len(v) > 1}
                    if clash:
                        rows = int(st.map(norm_variant).isin(clash).sum())
                        ex = "; ".join(f"{' / '.join(repr(x) for x in v[:4])}" for v in list(clash.values())[:3])
                        info["format_variants"] = {k: v for k, v in list(clash.items())[:20]}
                        flag("format_inconsistent", c, f"{len(clash)} 個類別有大小寫、空白或標點不同的寫法，例如 {ex}",
                             "統一寫法（去空白、統一大小寫、去尾端標點）後再編碼")
                if info["distinct"] > 0.95 * len(st) and len(st) > 50:
                    info["kind"] = "id-like"
                    flag("id_like", c, f"文字欄位幾乎每列都不同（{info['distinct']} 個值）", "多半是識別碼或自由文字；不要直接當類別特徵")
            info["top"] = {str(k): int(v) for k, v in st.value_counts().head(5).items()}
        cols[c] = info
    if long_tail:
        flag("long_tail", None, f"{len(long_tail)} 個數值欄位有超出四分位距 {OUTLIER_IQR:g} 倍的值：" + "、".join(long_tail),
             "多半是偏態分布的真實值；建模時考慮對數轉換或使用樹模型")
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
                flag("class_imbalance", target, f"最小類別只佔 {shares.min():.1%}", "切分與抽樣要分層；指標避免只看 accuracy")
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
                    flag("possible_leak", c, f"這個欄位單獨就幾乎完全預測 {target}（{how} = {score:.3f}）",
                         "確認它是否在預測當下就已知；若由目標衍生或事後才產生，必須排除")
    return {"rows": n, "columns": len(df.columns), "duplicate_rows": dup, "column_profiles": cols,
            "target": target, "target_relation": rel, "suspicions": sus}


def fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def render(p: dict, name: str, source: dict | None, sampled_from: int | None) -> str:
    tpl = (PLUGIN_ROOT / "templates/profile_report.md").read_text(encoding="utf-8")
    src = "沒有來源紀錄（直接讀檔）" if not source else (
        f"`{source.get('file')}`，來自 {source.get('source_type')} `{source.get('location')}`，"
        f"取數時間 {source.get('retrieved_at')}，{source.get('rows')} 列"
        + (f"；抽樣：{source['sampling']['method']}，比例 {source['sampling']['fraction']}，母體 {source['sampling']['population_rows']} 列" if source.get("sampling") else ""))
    if sampled_from:
        src += f"；本報告的統計以 {p['rows']} 列的固定種子抽樣計算（全部 {sampled_from} 列）"
    col_rows = []
    for c, i in p["column_profiles"].items():
        if "stats" in i:
            s = i["stats"]
            summ = f"中位數 {fmt(s['q50'])}，範圍 {fmt(s['q0'])} 到 {fmt(s['q100'])}"
        else:
            summ = "最常見：" + "、".join(f"{k}（{v}）" for k, v in list(i.get("top", {}).items())[:3])
        col_rows.append(f"| `{c}` | {i['kind']} | {i['missing']}（{i['missing_pct']}%） | {i['distinct']} | {summ} | {TODO} |")
    rel = p["target_relation"]
    rel_lines = []
    if p["target"]:
        if "class_shares" in rel:
            rel_lines.append("目標類別比例：" + "、".join(f"{k} {v:.1%}" for k, v in rel["class_shares"].items()))
        ranked = sorted(((c, r) for c, r in rel.items() if c != "class_shares"), key=lambda t: -t[1]["score"])
        rel_lines += ["", "| 欄位 | 關聯 | 量度 |", "|---|---|---|"] + [f"| `{c}` | {r['score']} | {r['measure']} |" for c, r in ranked[:15]]
    else:
        rel_lines.append("沒有指定目標欄位。")
    sus_rows = [f"| {s['id']} | {s['kind']} | {('`' + s['column'] + '`') if s['column'] else '整個資料表'} | {s['evidence']} | {s['suggestion']} |"
                for s in p["suspicions"]] or ["| - | - | - | 程式沒有找到疑點 | - |"]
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
                      "todo": "fill every （待填） in the report: what a row is, and what each column means"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
