#!/usr/bin/env python3
"""Export a data source to a read-only Parquet snapshot plus a source record.

The only supported way to run SQL in a vibe-data-sci project (SPEC 7.4):
- Only one SELECT (or WITH ... SELECT) statement is accepted; write and schema
  statements are refused with the same patterns as hooks/guard_sql.py.
- Connections open read-only: SQLite with mode=ro and PRAGMA query_only;
  PostgreSQL and Redshift in a READ ONLY transaction; MySQL with
  SET SESSION TRANSACTION READ ONLY. The database account must be read-only too.
- Snapshots are immutable: an existing name is refused, and both output files
  are made read-only (mode 0444).

Outputs, in <project>/data/raw/:
  <name>.parquet        the data
  <name>.source.json    location, query, time, rows, columns, sha256, sampling

Source types and verification status:
  csv, excel, parquet, sqlite   tested
  api (HTTP GET, JSON)          tested against a local server only
  postgres, mysql               implemented, not verified against a live server
  bigquery, snowflake, redshift implemented, NOT verified with a real connection (SPEC 13)

Usage:
  snapshot.py --name NAME --source-type TYPE --location LOC [--sql SQL | --sql-file F]
              [--url-env VAR] [--sheet all|NAME] [--sample-frac F --stratify COL --seed N]
              [--json-path a.b] [--header-env 'Header=ENVVAR'] [--project DIR] [--note TEXT]
Prints the source record as JSON. Exit 1 with {"error": ...} on any refusal or failure.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "hooks"))
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

FILE_TYPES = {"csv", "excel", "parquet"}
SQL_TYPES = {"sqlite", "postgres", "mysql", "bigquery", "snowflake", "redshift"}
UNVERIFIED = {"postgres": "not verified against a live server", "mysql": "not verified against a live server",
              "bigquery": "NOT verified with a real connection", "snowflake": "NOT verified with a real connection",
              "redshift": "NOT verified with a real connection"}
CHUNK = 200_000


class Refused(Exception):
    pass


def project_root(arg: str | None) -> Path:
    if arg:
        return Path(arg).resolve()
    import state
    p = state.find_project()
    if p is None:
        raise Refused("no vibe-data-sci project here; run /vibe-data-sci:init first or pass --project")
    return p


# ---------------------------------------------------------------- SQL policy

def strip_sql(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)  # literals cannot hide keywords from the checks below


def check_select(sql: str) -> None:
    import guard_sql
    bare = strip_sql(sql).strip().rstrip(";").strip()
    if not bare:
        raise Refused("empty SQL")
    if ";" in bare:
        raise Refused("only one statement is allowed")
    if not re.match(r"^\(?\s*(SELECT|WITH)\b", bare, re.IGNORECASE):
        raise Refused("only SELECT queries are allowed (a statement must start with SELECT or WITH)")
    for rx, name in guard_sql.WRITE_RE:
        if rx.search(bare):
            raise Refused(f"the query contains a {name} statement; databases are read-only")


# ---------------------------------------------------------------- readers

def sample_frame(df, frac, stratify, rng):
    import numpy as np
    if not frac:
        return df
    if stratify:
        keep = np.zeros(len(df), dtype=bool)
        for _, idx in df.groupby(stratify, dropna=False).indices.items():
            keep[idx] = rng.random(len(idx)) < frac
        return df[keep]
    return df[rng.random(len(df)) < frac]


def read_chunks(a):
    """Yield DataFrame chunks for the source. Small sources yield one chunk."""
    import pandas as pd
    t = a.source_type
    if t == "csv":
        yield from pd.read_csv(a.location, chunksize=CHUNK, low_memory=False)
    elif t == "parquet":
        import pyarrow.parquet as pq
        f = pq.ParquetFile(a.location)
        for b in f.iter_batches(batch_size=CHUNK):
            yield b.to_pandas()
    elif t == "excel":
        sheets = pd.read_excel(a.location, sheet_name=None if a.sheet in (None, "all") else a.sheet)
        if isinstance(sheets, dict):
            frames = []
            for name, df in sheets.items():
                df = df.copy()
                df["_sheet"] = name
                frames.append(df)
            yield pd.concat(frames, ignore_index=True)
        else:
            yield sheets
    elif t == "sqlite":
        import sqlite3
        path = Path(a.location).resolve()
        if not path.exists():
            raise Refused(f"database file not found: {path}")
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.execute("PRAGMA query_only = ON")
        try:
            yield from pd.read_sql_query(a.sql, con, chunksize=CHUNK)
        finally:
            con.close()
    elif t in ("postgres", "redshift", "mysql"):
        url = os.environ.get(a.url_env or "")
        if not url:
            raise Refused(f"--url-env must name an environment variable that holds the connection URL (got {a.url_env!r})")
        import sqlalchemy as sa
        eng = sa.create_engine(url)
        with eng.connect() as con:
            if t == "mysql":
                con.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")
            else:
                con.exec_driver_sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            yield from pd.read_sql_query(sa.text(a.sql), con, chunksize=CHUNK)
    elif t == "bigquery":
        from google.cloud import bigquery  # NOT verified with a real connection
        client = bigquery.Client()
        yield client.query(a.sql).to_dataframe()
    elif t == "snowflake":
        import snowflake.connector  # NOT verified with a real connection
        cfg = json.loads(os.environ.get(a.url_env or "", "{}"))
        con = snowflake.connector.connect(**cfg)
        try:
            cur = con.cursor()
            cur.execute(a.sql)
            for batch in cur.fetch_pandas_batches():
                yield batch
        finally:
            con.close()
    elif t == "api":
        yield read_api(a)
    else:
        raise Refused(f"unknown source type {t}")


def read_api(a):
    import urllib.request
    import pandas as pd
    headers = {"Accept": "application/json", "User-Agent": "vibe-data-sci-snapshot"}
    for spec in a.header_env or []:
        name, _, var = spec.partition("=")
        if not os.environ.get(var):
            raise Refused(f"environment variable {var} for header {name} is not set")
        headers[name] = os.environ[var]
    req = urllib.request.Request(a.location, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        doc = json.loads(r.read().decode("utf-8"))
    for key in (a.json_path or "").split(".") if a.json_path else []:
        doc = doc[key]
    if not isinstance(doc, list):
        raise Refused("the API response (after --json-path) is not a list of records")
    return pd.json_normalize(doc)


# ---------------------------------------------------------------- main

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def canon(p: str | Path) -> str:
    return unicodedata.normalize("NFC", os.path.realpath(p)).casefold()


def run(a) -> dict:
    import numpy as np
    import pandas as pd
    project = project_root(a.project)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", a.name):
        raise Refused("--name must be letters, digits, '-' or '_'")
    raw = project / "data/raw"
    out, rec_path = raw / f"{a.name}.parquet", raw / f"{a.name}.source.json"
    if out.exists() or rec_path.exists():
        raise Refused(f"snapshot {a.name} already exists; snapshots are immutable, choose a new --name")
    if a.source_type in FILE_TYPES | {"sqlite"}:
        loc = canon(a.location)
        holdout = canon(project / "data/holdout")
        if loc == holdout or loc.startswith(holdout + os.sep):
            raise Refused("the source is inside data/holdout/; the holdout set is not a data source")
        if not Path(a.location).exists():
            raise Refused(f"source not found: {a.location}")
    if a.sql_file:
        a.sql = Path(a.sql_file).read_text(encoding="utf-8")
    if a.source_type in SQL_TYPES:
        if not a.sql:
            raise Refused(f"--sql is required for source type {a.source_type}")
        check_select(a.sql)
    elif a.sql:
        raise Refused(f"--sql does not apply to source type {a.source_type}")
    if a.stratify and not a.sample_frac:
        raise Refused("--stratify needs --sample-frac")
    if a.sample_frac is not None and not (0 < a.sample_frac < 1):
        raise Refused("--sample-frac must be between 0 and 1")
    rng = np.random.default_rng(a.seed)
    parts, population = [], 0
    for chunk in read_chunks(a):
        population += len(chunk)
        if a.stratify and a.stratify not in chunk.columns:
            raise Refused(f"--stratify column {a.stratify!r} is not in the data")
        parts.append(sample_frame(chunk, a.sample_frac, a.stratify, rng))
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    raw.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    os.chmod(out, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    location = a.location if a.source_type not in ("postgres", "mysql", "redshift", "snowflake") else f"env:{a.url_env}"
    rec = {
        "name": a.name,
        "source_type": a.source_type,
        "location": str(Path(location).resolve()) if a.source_type in FILE_TYPES | {"sqlite"} else location,
        "sheet": a.sheet if a.source_type == "excel" else None,
        "query": a.sql,
        "retrieved_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "rows": int(len(df)),
        "columns": {c: str(t) for c, t in df.dtypes.items()},
        "file": str(out.relative_to(project)),
        "bytes": out.stat().st_size,
        "sha256": sha256(out),
        "sampling": None if not a.sample_frac else {
            "method": "stratified Bernoulli" if a.stratify else "Bernoulli",
            "fraction": a.sample_frac, "stratify": a.stratify, "seed": a.seed, "population_rows": int(population),
        },
        "verification": UNVERIFIED.get(a.source_type, "tested"),
        "note": a.note,
        "tool": "skills/data-access/scripts/snapshot.py",
    }
    rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(rec_path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Export a data source to a read-only Parquet snapshot and a source record.")
    ap.add_argument("--name", required=True, help="snapshot name; becomes data/raw/<name>.parquet")
    ap.add_argument("--source-type", required=True, choices=sorted(FILE_TYPES | SQL_TYPES | {"api"}))
    ap.add_argument("--location", required=True, help="file path, database file, or URL; for server databases a label")
    ap.add_argument("--sql", help="one SELECT query (SQL sources)")
    ap.add_argument("--sql-file", help="file that holds the SELECT query")
    ap.add_argument("--url-env", help="environment variable that holds the connection URL (postgres, mysql, redshift) or JSON config (snowflake)")
    ap.add_argument("--sheet", default="all", help="Excel sheet name, or 'all' to stack every sheet with a _sheet column")
    ap.add_argument("--sample-frac", type=float, help="keep this fraction of rows (from estimate_size.py)")
    ap.add_argument("--stratify", help="sample within each value of this column (use for an imbalanced target)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json-path", help="dot path to the list of records in an API response")
    ap.add_argument("--header-env", action="append", help="HTTP header from an environment variable, as Header=ENVVAR")
    ap.add_argument("--project", help="project root (default: nearest vibe-data-sci project above the cwd)")
    ap.add_argument("--note", help="free text kept in the source record")
    a = ap.parse_args()
    try:
        rec = run(a)
    except Refused as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(rec, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
