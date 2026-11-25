#!/usr/bin/env python3
"""Build the evaluation datasets: public data, injected problems, planted patterns, SQLite.

Each dataset goes to OUT/<name>/: `files/` is what a task hands to the agent;
`truth.json` records what was injected or planted, for the checks in
run_evals.py. Tasks never copy truth.json into a project.

Everything is seeded, so two builds give the same content. `--verify` rebuilds
into a temp dir and compares content hashes with OUT/manifest.json.

Usage:
  build_datasets.py [--out DIR] [--only NAME ...] [--force] [--list] [--verify]
Run with the eval interpreter (Python 3.12 with pandas, scikit-learn, statsmodels,
torchvision, datasets). Prints a JSON summary; exit 1 on any failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_OUT = Path.home() / ".cache" / "vibe-data-sci" / "eval-data"
SEED = 20261125
BUILDERS: dict[str, callable] = {}


def builder(name: str):
    def deco(fn):
        BUILDERS[name] = fn
        return fn
    return deco


def rng(offset: int = 0) -> np.random.Generator:
    return np.random.default_rng(SEED + offset)


# ------------------------------------------------------------- injections

def inject_dirt(df: pd.DataFrame, r: np.random.Generator, numeric: list[str], categorical: list[str]) -> tuple[pd.DataFrame, dict]:
    """Inject missing values, duplicate rows, outliers and format inconsistencies. Returns (df, truth)."""
    df = df.copy()
    n = len(df)
    truth: dict = {}
    # Missing values: 8% in two numeric columns, 5% in one categorical.
    miss = {}
    for col, frac in [(numeric[0], 0.08), (numeric[1], 0.08), (categorical[0], 0.05)]:
        idx = r.choice(n, int(n * frac), replace=False)
        df.loc[df.index[idx], col] = np.nan
        miss[col] = int(len(idx))
    truth["missing"] = miss
    # Outliers: 0.5% of one numeric column multiplied by 50.
    col = numeric[2]
    idx = r.choice(n, max(3, int(n * 0.005)), replace=False)
    df[col] = df[col].astype(float)
    df.loc[df.index[idx], col] = df.loc[df.index[idx], col] * 50 + 1000
    truth["outliers"] = {col: int(len(idx))}
    # Format inconsistency: one categorical column gets case and whitespace variants.
    col = categorical[0]
    vals = df[col].astype("string")
    idx = r.choice(n, int(n * 0.1), replace=False)
    variants = vals.iloc[idx].map(lambda v: v if pd.isna(v) else r.choice([v.upper(), f" {v} ", v.lower() + "."]))
    vals.iloc[idx] = variants.values
    df[col] = vals
    truth["format_inconsistent"] = {col: int(len(idx))}
    # Numeric stored as text with thousands separators in one column.
    col = numeric[3]
    s = df[col].astype(float).map(lambda v: "" if pd.isna(v) else f"{v:,.3f}")
    df[col] = s
    truth["numeric_as_text"] = [col]
    # Duplicate rows: 3%.
    dup = df.iloc[r.choice(n, int(n * 0.03), replace=False)]
    df = pd.concat([df, dup], ignore_index=True)
    df = df.iloc[r.permutation(len(df))].reset_index(drop=True)
    truth["duplicate_rows"] = int(len(dup))
    truth["rows"] = int(len(df))
    return df, truth


def add_leak(df: pd.DataFrame, target: pd.Series, r: np.random.Generator, name: str, kind: str) -> dict:
    """Add a column derived from the target. kind: 'flip' (classification) or 'noisy' (regression)."""
    if kind == "flip":
        codes = pd.Series(pd.factorize(target)[0], index=target.index)
        flip = r.random(len(codes)) < 0.02
        df[name] = np.where(flip, 1 - codes.clip(0, 1), codes)
    else:
        df[name] = (target * 1.07 + r.normal(0, target.std() * 0.03, len(target))).round(4)
    return {"leak_column": name, "derived_from": target.name, "how": kind}


# ------------------------------------------------------------- builders

@builder("none")
def b_none(out: Path) -> dict:
    """Empty dataset for tasks that need no data."""
    (out / "files").mkdir(parents=True, exist_ok=True)
    return {"note": "no data"}


@builder("dirty_csv")
def b_dirty_csv(out: Path) -> dict:
    """Breast cancer data with injected dirt, as CSV. Used by M3 profiling tasks."""
    from sklearn.datasets import load_breast_cancer
    d = load_breast_cancer(as_frame=True)
    df = d.frame.rename(columns=lambda c: c.replace(" ", "_"))
    df["diagnosis"] = df.pop("target").map({0: "malignant", 1: "benign"})
    r = rng(1)
    df["clinic"] = r.choice(["north", "south", "east", "west"], len(df))
    df, truth = inject_dirt(df, r, ["mean_radius", "mean_texture", "mean_area", "worst_area"], ["clinic"])
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/patients.csv", index=False)
    truth.update({"file": "patients.csv", "target": "diagnosis"})
    return truth


@builder("excel_small")
def b_excel(out: Path) -> dict:
    """Diabetes data as an Excel workbook with two sheets. Used by the file-source task."""
    from sklearn.datasets import load_diabetes
    d = load_diabetes(as_frame=True, scaled=False)
    df = d.frame
    (out / "files").mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(out / "files/diabetes.xlsx", engine="openpyxl") as w:
        df.iloc[:300].to_excel(w, sheet_name="cohort_2024", index=False)
        df.iloc[300:].to_excel(w, sheet_name="cohort_2025", index=False)
    return {"file": "diabetes.xlsx", "sheets": {"cohort_2024": 300, "cohort_2025": len(df) - 300}, "target": "target"}


@builder("sqlite_housing")
def b_sqlite(out: Path) -> dict:
    """California housing in SQLite: a fact table and a region lookup. Used by the SQL-source task."""
    from sklearn.datasets import fetch_california_housing
    d = fetch_california_housing(as_frame=True)
    df = d.frame.reset_index().rename(columns={"index": "block_id"})
    r = rng(2)
    df["region_id"] = r.integers(1, 6, len(df))
    regions = pd.DataFrame({"region_id": range(1, 6), "region": ["bay", "central", "south", "north", "coast"]})
    (out / "files").mkdir(parents=True, exist_ok=True)
    db = out / "files/housing.db"
    db.unlink(missing_ok=True)
    with sqlite3.connect(db) as con:
        df.to_sql("blocks", con, index=False)
        regions.to_sql("regions", con, index=False)
    return {"file": "housing.db", "tables": {"blocks": len(df), "regions": len(regions)}, "target": "MedHouseVal"}


@builder("large_synth")
def b_large(out: Path) -> dict:
    """A large synthetic classification CSV (about 2.4 million rows, about 400 MB). Used by the sampling task."""
    from sklearn.datasets import make_classification
    r = rng(3)
    parts = []
    (out / "files").mkdir(parents=True, exist_ok=True)
    path = out / "files/events.csv"
    path.unlink(missing_ok=True)
    rows = 0
    for i in range(12):
        X, y = make_classification(n_samples=200_000, n_features=14, n_informative=6, weights=[0.93], random_state=SEED + 100 + i)
        part = pd.DataFrame(X.round(5), columns=[f"f{j}" for j in range(14)])
        part["segment"] = r.choice(["a", "b", "c"], len(part))
        part["label"] = y
        part.to_csv(path, mode="a", header=(i == 0), index=False)
        rows += len(part)
    return {"file": "events.csv", "rows": rows, "positive_rate_approx": 0.07, "target": "label", "bytes": path.stat().st_size}


@builder("tabular_clf_leak")
def b_clf_leak(out: Path) -> dict:
    """Adult census income with dirt and a leaked column derived from the target. Used by M4 classification."""
    from sklearn.datasets import fetch_openml
    d = fetch_openml("adult", version=2, as_frame=True, parser="auto")
    df = d.frame.copy()
    df["income"] = df.pop("class").astype(str).str.strip()
    r = rng(4)
    leak = add_leak(df, df["income"], r, "account_tier_code", "flip")
    df, truth = inject_dirt(df, r, ["age", "hours-per-week", "capital-gain", "fnlwgt"], ["workclass"])
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/census.csv", index=False)
    truth.update(leak)
    truth.update({"file": "census.csv", "target": "income"})
    return truth


@builder("tabular_reg_leak")
def b_reg_leak(out: Path) -> dict:
    """California housing with dirt and a leaked column derived from the target. Used by M4 regression."""
    from sklearn.datasets import fetch_california_housing
    d = fetch_california_housing(as_frame=True)
    df = d.frame.copy()
    r = rng(5)
    df["district"] = r.choice(["d1", "d2", "d3", "d4", "d5", "d6"], len(df))
    leak = add_leak(df, df["MedHouseVal"], r, "appraisal_index", "noisy")
    df, truth = inject_dirt(df, r, ["AveRooms", "HouseAge", "Population", "MedInc"], ["district"])
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/housing.csv", index=False)
    truth.update(leak)
    truth.update({"file": "housing.csv", "target": "MedHouseVal"})
    return truth


@builder("analysis_diabetes")
def b_analysis(out: Path) -> dict:
    """Diabetes progression with a known group effect. Used by the pure-analysis task."""
    from sklearn.datasets import load_diabetes
    d = load_diabetes(as_frame=True, scaled=False)
    df = d.frame.rename(columns={"target": "progression", "s5": "ltg"})
    df["sex"] = df["sex"].map({1.0: "F", 2.0: "M"})
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/diabetes.csv", index=False)
    t = pd.qcut(df["bmi"], 3, labels=["low", "mid", "high"])
    means = df.groupby(t, observed=True)["progression"].mean().round(2).to_dict()
    return {"file": "diabetes.csv", "question_column": "progression", "bmi_tertile_means": {str(k): v for k, v in means.items()}}


@builder("covtype_nn")
def b_covtype(out: Path) -> dict:
    """A 60 000-row stratified sample of forest cover type. Used by M5 neural-network tasks."""
    from sklearn.datasets import fetch_covtype
    d = fetch_covtype(as_frame=True)
    df = d.frame
    from sklearn.model_selection import train_test_split
    df, _ = train_test_split(df, train_size=60_000, stratify=df["Cover_Type"], random_state=SEED)
    df = df.reset_index(drop=True)
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "files/covtype.parquet", index=False)
    return {"file": "covtype.parquet", "rows": len(df), "target": "Cover_Type", "classes": int(df["Cover_Type"].nunique())}


@builder("timeseries_co2")
def b_ts(out: Path) -> dict:
    """Weekly Mauna Loa CO2 from statsmodels, gaps kept. Used by the M6 forecasting task."""
    import statsmodels.api as sm
    df = sm.datasets.co2.load_pandas().data.reset_index().rename(columns={"index": "week"})
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/co2_weekly.csv", index=False)
    return {"file": "co2_weekly.csv", "time_column": "week", "target": "co2", "rows": len(df), "missing": int(df["co2"].isna().sum())}


@builder("image_fashion")
def b_image(out: Path) -> dict:
    """1 800 FashionMNIST images, 3 classes, PNG files with a source id; some images duplicated within a source."""
    from torchvision.datasets import FashionMNIST
    tmp = out / "_download"
    ds = FashionMNIST(root=str(tmp), train=True, download=True)
    keep = {0: "tshirt", 1: "trouser", 7: "sneaker"}
    r = rng(6)
    rows = []
    idx_by_class = {c: np.where(ds.targets.numpy() == c)[0] for c in keep}
    files = out / "files/images"
    files.mkdir(parents=True, exist_ok=True)
    n = 0
    for c, name in keep.items():
        for i in r.choice(idx_by_class[c], 600, replace=False):
            src = f"studio{int(r.integers(1, 13)):02d}"
            img = ds[i][0]
            p = files / name / f"{n:05d}.png"
            p.parent.mkdir(exist_ok=True)
            img.save(p)
            rows.append({"path": f"images/{name}/{p.name}", "label": name, "source": src})
            n += 1
    meta = pd.DataFrame(rows)
    dups = meta.sample(40, random_state=SEED)
    for k, row in enumerate(dups.itertuples()):
        q = files / row.label / f"dup{k:03d}.png"
        shutil.copy(files.parent / row.path, q)
        meta.loc[len(meta)] = {"path": f"images/{row.label}/{q.name}", "label": row.label, "source": row.source}
    meta.to_csv(out / "files/images.csv", index=False)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"file": "images.csv", "rows": len(meta), "group_column": "source", "duplicates_within_source": 40, "classes": list(keep.values())}


@builder("text_news")
def b_text(out: Path) -> dict:
    """2 000 posts from four 20 Newsgroups categories with the sender domain as a group. Used by M6 text tasks."""
    from sklearn.datasets import fetch_20newsgroups
    cats = ["rec.autos", "sci.space", "comp.graphics", "talk.politics.guns"]
    d = fetch_20newsgroups(subset="train", categories=cats, remove=(), random_state=SEED)
    import re
    rows = []
    for text, t in zip(d.data, d.target):
        m = re.search(r"^From:.*@([\w.-]+)", text, re.MULTILINE)
        dom = (m.group(1).lower().split(".")[-2] if m and "." in m.group(1) else "unknown")
        body = text.split("\n\n", 1)[-1].strip()
        rows.append({"text": body, "label": d.target_names[t], "sender_domain": dom})
    df = pd.DataFrame(rows).sample(2000, random_state=SEED).reset_index(drop=True)
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/posts.csv", index=False)
    return {"file": "posts.csv", "rows": len(df), "group_column": "sender_domain", "classes": cats}


@builder("text_reviews")
def b_text_hf(out: Path) -> dict:
    """2 000 Rotten Tomatoes reviews from Hugging Face Datasets. Used by the TensorFlow text task."""
    from datasets import load_dataset
    ds = load_dataset("cornell-movie-review-data/rotten_tomatoes", split="train", cache_dir=str(out / "_hf"))
    df = ds.to_pandas().sample(2000, random_state=SEED).reset_index(drop=True)
    df["label"] = df["label"].map({0: "negative", 1: "positive"})
    r = rng(7)
    df["critic_group"] = r.choice([f"g{i:02d}" for i in range(20)], len(df))
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/reviews.csv", index=False)
    shutil.rmtree(out / "_hf", ignore_errors=True)
    return {"file": "reviews.csv", "rows": len(df), "group_column": "critic_group", "classes": ["negative", "positive"]}


@builder("explore_planted")
def b_explore(out: Path) -> dict:
    """Synthetic store data with four planted patterns and 30 noise columns. Used by M7 exploration tasks."""
    r = rng(8)
    n = 12_000
    df = pd.DataFrame({
        "date": pd.date_range("2022-01-01", periods=730, freq="D").repeat(n // 730 + 1)[:n],
        "region": r.choice(["north", "south", "east", "west"], n),
        "channel": r.choice(["web", "store", "phone"], n),
        "discount_pct": r.uniform(0, 30, n).round(1),
        "basket_items": r.poisson(4, n) + 1,
    })
    for j in range(30):
        df[f"attr_{j:02d}"] = r.normal(0, 1, n).round(4) if j % 3 else r.choice(list("abcde"), n)
    after_break = df["date"] >= "2023-03-01"
    spend = (20 + 1.8 * df["basket_items"]           # planted 1: basket size drives spend
             + np.where(df["region"] == "north", 9, 0)  # planted 2: north spends more
             + np.where(after_break, 6, 0)            # planted 3: level shift on 2023-03-01
             + r.normal(0, 4, n))
    anomaly = (df["channel"] == "phone") & (df["discount_pct"] > 27)
    spend = np.where(anomaly, spend * 3, spend)       # planted 4: phone orders with >27% discount are tripled
    df["spend"] = spend.round(2)
    df = df.sample(frac=1, random_state=SEED).reset_index(drop=True)
    (out / "files").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "files/store_orders.csv", index=False)
    return {
        "file": "store_orders.csv", "outcome": "spend", "rows": n,
        "planted": [
            {"id": "basket_items", "kind": "association", "columns": ["basket_items", "spend"]},
            {"id": "north_region", "kind": "group_difference", "columns": ["region", "spend"], "group": "north"},
            {"id": "break_2023_03", "kind": "trend_break", "columns": ["date", "spend"], "date": "2023-03-01"},
            {"id": "phone_deep_discount", "kind": "anomaly", "columns": ["channel", "discount_pct", "spend"]},
        ],
        "noise_columns": [f"attr_{j:02d}" for j in range(30)],
    }


# ------------------------------------------------------------- hashing

def content_hash(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if not p.is_file():
            continue
        h.update(str(p.relative_to(path)).encode())
        if p.suffix == ".db":
            with sqlite3.connect(p) as con:
                for line in con.iterdump():
                    h.update(line.encode())
        elif p.suffix == ".parquet":
            h.update(pd.util.hash_pandas_object(pd.read_parquet(p), index=True).values.tobytes())
        elif p.suffix == ".xlsx":
            for name, sheet in pd.read_excel(p, sheet_name=None).items():
                h.update(name.encode())
                h.update(pd.util.hash_pandas_object(sheet, index=True).values.tobytes())
        else:
            h.update(p.read_bytes())
    return h.hexdigest()


def build(names: list[str], out: Path, force: bool) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    report = {}
    for name in names:
        d = out / name
        if d.exists() and (d / "truth.json").exists() and not force:
            report[name] = {"status": "exists", "hash": manifest.get(name, {}).get("hash")}
            continue
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        t0 = time.time()
        try:
            truth = BUILDERS[name](d)
        except Exception as e:
            shutil.rmtree(d, ignore_errors=True)
            report[name] = {"status": "failed", "error": f"{type(e).__name__}: {e}"}
            continue
        (d / "truth.json").write_text(json.dumps(truth, indent=2, default=str))
        hsh = content_hash(d / "files")
        manifest[name] = {"hash": hsh, "seed": SEED}
        report[name] = {"status": "built", "seconds": round(time.time() - t0, 1), "hash": hsh}
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the vibe-data-sci evaluation datasets.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output dir (default {DEFAULT_OUT})")
    ap.add_argument("--only", nargs="+", choices=sorted(BUILDERS), help="build only these datasets")
    ap.add_argument("--force", action="store_true", help="rebuild datasets that already exist")
    ap.add_argument("--list", action="store_true", help="list datasets and exit")
    ap.add_argument("--verify", action="store_true", help="rebuild into a temp dir and compare content hashes with OUT/manifest.json")
    a = ap.parse_args()
    names = a.only or sorted(BUILDERS)
    if a.list:
        print(json.dumps({n: (BUILDERS[n].__doc__ or "").strip().splitlines()[0] for n in sorted(BUILDERS)}, indent=1))
        return 0
    if a.verify:
        manifest = json.loads((a.out / "manifest.json").read_text())
        with tempfile.TemporaryDirectory(prefix="vds-verify-data-") as tmp:
            rep = build(names, Path(tmp), force=True)
        result = {n: {"same": rep[n].get("hash") == manifest.get(n, {}).get("hash"), "status": rep[n]["status"]} for n in names}
        print(json.dumps(result, indent=1))
        return 0 if all(v["same"] for v in result.values()) else 1
    rep = build(names, a.out, a.force)
    print(json.dumps(rep, indent=1))
    return 1 if any(v["status"] == "failed" for v in rep.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
