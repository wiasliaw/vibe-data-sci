#!/usr/bin/env python3
"""Measure a data source before loading it, and recommend how to load it.

Estimates rows, columns and in-memory size from a sample, compares the size
with the data memory budget in project_profile.md, and returns exactly one of:

  full       the whole source fits in the budget: load it all
  sample     a file is too large: snapshot a sample of `suggested_sample_frac`
  aggregate  a database result is too large: compute summaries in the database
             (GROUP BY, COUNT, AVG) and snapshot a sample for row-level work

With --target it also reports the class shares and sets `stratify` when the
smallest class is under 20% of rows, so the sample keeps the minority class.

Same source types and SQL policy as snapshot.py (only SELECT; read-only
connections). Server databases and warehouses: not verified (see snapshot.py).

Usage:
  estimate_size.py --source-type TYPE --location LOC [--sql SQL] [--url-env VAR]
                   [--sheet all|NAME] [--target COL] [--budget-mb N] [--project DIR]
Prints one JSON object. Exit 1 with {"error": ...} on failure.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import snapshot  # noqa: E402

PROBE_ROWS = 20_000
MIN_CLASS_SHARE = 0.20
SAFETY = 0.8  # aim the sample at 80% of the budget


def budget_mb(project: Path | None) -> tuple[int | None, str]:
    if project is None:
        return None, "no project"
    p = project / "project_profile.md"
    if not p.exists():
        return None, "project_profile.md missing"
    m = re.search(r'"data_memory_budget_mb":\s*(\d+)', p.read_text(encoding="utf-8"))
    return (int(m.group(1)), "project_profile.md") if m else (None, "no budget in project_profile.md")


def probe(a):
    """Return (head DataFrame, total rows or None, bytes on disk or None)."""
    import pandas as pd
    t = a.source_type
    if t == "csv":
        size = os.path.getsize(a.location)
        head = pd.read_csv(a.location, nrows=PROBE_ROWS, low_memory=False)
        if len(head) < PROBE_ROWS:
            return head, len(head), size
        with open(a.location, "rb") as f:
            f.readline()
            sample = f.read(8 << 20)
        lines = sample.count(b"\n") or 1
        rows = int(size / (len(sample) / lines))
        return head, rows, size
    if t == "parquet":
        import pyarrow.parquet as pq
        f = pq.ParquetFile(a.location)
        head = next(f.iter_batches(batch_size=PROBE_ROWS)).to_pandas()
        return head, f.metadata.num_rows, os.path.getsize(a.location)
    if t == "excel":
        df = next(snapshot.read_chunks(a))
        return df, len(df), os.path.getsize(a.location)
    if t == "sqlite":
        import sqlite3
        snapshot.check_select(a.sql)
        con = sqlite3.connect(f"file:{Path(a.location).resolve()}?mode=ro", uri=True)
        con.execute("PRAGMA query_only = ON")
        try:
            q = a.sql.strip().rstrip(";")
            rows = con.execute(f"SELECT COUNT(*) FROM ({q}) AS vds_q").fetchone()[0]
            head = pd.read_sql_query(f"SELECT * FROM ({q}) AS vds_q LIMIT {PROBE_ROWS}", con)
        finally:
            con.close()
        return head, rows, None
    if t in ("postgres", "mysql", "redshift"):
        snapshot.check_select(a.sql)
        url = os.environ.get(a.url_env or "")
        if not url:
            raise snapshot.Refused("--url-env must name an environment variable that holds the connection URL")
        import sqlalchemy as sa  # not verified against a live server
        q = a.sql.strip().rstrip(";")
        with sa.create_engine(url).connect() as con:
            con.exec_driver_sql("SET SESSION TRANSACTION READ ONLY" if t == "mysql" else "SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            rows = con.execute(sa.text(f"SELECT COUNT(*) FROM ({q}) AS vds_q")).scalar()
            head = pd.read_sql_query(sa.text(f"SELECT * FROM ({q}) AS vds_q LIMIT {PROBE_ROWS}"), con)
        return head, int(rows), None
    if t == "bigquery":
        snapshot.check_select(a.sql)
        from google.cloud import bigquery  # NOT verified with a real connection
        client = bigquery.Client()
        q = a.sql.strip().rstrip(";")
        rows = list(client.query(f"SELECT COUNT(*) AS n FROM ({q})").result())[0].n
        head = client.query(f"SELECT * FROM ({q}) LIMIT {PROBE_ROWS}").to_dataframe()
        return head, int(rows), None
    if t == "snowflake":
        snapshot.check_select(a.sql)
        raise snapshot.Refused("estimate_size.py does not support snowflake yet; run snapshot.py with a LIMIT to measure")
    if t == "api":
        df = snapshot.read_api(a)
        return df, len(df), None
    raise snapshot.Refused(f"unknown source type {t}")


def run(a) -> dict:
    project = Path(a.project).resolve() if a.project else None
    if project is None:
        import state
        project = state.find_project()
    head, rows, disk = probe(a)
    per_row = head.memory_usage(deep=True).sum() / max(len(head), 1)
    est_mb = round(per_row * (rows or len(head)) / 2**20, 1)
    budget, budget_src = (a.budget_mb, "--budget-mb") if a.budget_mb else budget_mb(project)
    out = {
        "source_type": a.source_type, "location": a.location,
        "rows_estimate": rows, "rows_exact": a.source_type not in ("csv",) or (rows is not None and rows < PROBE_ROWS),
        "columns": len(head.columns), "bytes_on_disk": disk, "memory_estimate_mb": est_mb,
        "budget_mb": budget, "budget_source": budget_src,
    }
    if budget is None:
        raise snapshot.Refused(f"no data memory budget ({budget_src}); run probe_env.py --write or pass --budget-mb")
    if est_mb <= budget:
        out["recommendation"] = "full"
    else:
        out["recommendation"] = "aggregate" if a.source_type in snapshot.SQL_TYPES else "sample"
        out["suggested_sample_frac"] = round(max(min(budget * SAFETY / est_mb, 0.99), 1e-4), 4)
    if a.target:
        if a.target not in head.columns:
            raise snapshot.Refused(f"--target {a.target!r} is not a column")
        shares = head[a.target].value_counts(normalize=True, dropna=False)
        out["target_shares_in_probe"] = {str(k): round(float(v), 4) for k, v in shares.items()}
        out["stratify"] = bool(len(shares) > 1 and shares.min() < MIN_CLASS_SHARE)
    out["reason"] = {
        "full": f"about {est_mb} MB in memory fits the {budget} MB budget",
        "sample": f"about {est_mb} MB in memory exceeds the {budget} MB budget; snapshot a sample",
        "aggregate": f"about {est_mb} MB exceeds the {budget} MB budget; summarize in the database, sample for row-level work",
    }[out["recommendation"]]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Estimate a source's size and recommend full, sample or aggregate.")
    ap.add_argument("--source-type", required=True, choices=sorted(snapshot.FILE_TYPES | snapshot.SQL_TYPES | {"api"}))
    ap.add_argument("--location", required=True)
    ap.add_argument("--sql")
    ap.add_argument("--url-env")
    ap.add_argument("--sheet", default="all")
    ap.add_argument("--json-path")
    ap.add_argument("--header-env", action="append")
    ap.add_argument("--target", help="target column; reports class shares and whether to stratify")
    ap.add_argument("--budget-mb", type=int, help="override the budget from project_profile.md")
    ap.add_argument("--project")
    a = ap.parse_args()
    sys.path.insert(0, str(snapshot.PLUGIN_ROOT / "scripts"))
    try:
        out = run(a)
    except snapshot.Refused as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
