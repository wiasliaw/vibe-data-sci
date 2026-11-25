#!/usr/bin/env python3
"""PreToolUse hook: block non-query SQL and database CLIs in shell commands.

The hook sees only the command text. SQL inside a script is not visible here;
snapshot.py opens every connection read-only and refuses non-query statements,
and the database account itself must be read-only (SPEC 7.4).

Exit 0 allows, exit 2 blocks.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import state  # noqa: E402

SHELL_TOOLS = {"Bash", "Monitor", "PowerShell"}

DB_CLIS = {
    "sqlite3", "sqlite", "psql", "pg_dump", "pg_restore", "mysql", "mariadb", "mysqldump", "mysqlsh",
    "sqlcmd", "bcp", "sqlplus", "duckdb", "bq", "snowsql", "snow", "clickhouse-client", "clickhouse",
    "mongosh", "mongo", "redis-cli", "cqlsh", "isql", "usql", "trino", "presto", "hive", "beeline",
}

_OBJ = r"(TABLE|VIEW|INDEX|SCHEMA|DATABASE|SEQUENCE|FUNCTION|PROCEDURE|TRIGGER|USER|ROLE|TYPE|MATERIALIZED\s+VIEW|EXTENSION)"
WRITE_SQL = [
    (r"\bINSERT\s+(OR\s+\w+\s+)?INTO\b", "INSERT"),
    (r"\bREPLACE\s+INTO\b", "REPLACE"),
    (r"\bUPDATE\s+[\w.\"`\[\]]+\s+SET\b", "UPDATE"),
    (r"\bDELETE\s+FROM\b", "DELETE"),
    (r"\bMERGE\s+INTO\b", "MERGE"),
    (r"\bUPSERT\s+INTO\b", "UPSERT"),
    (r"\bTRUNCATE\s+(TABLE\s+)?[\w.\"`]+", "TRUNCATE"),
    (rf"\bDROP\s+{_OBJ}\b", "DROP"),
    (rf"\bCREATE\s+(OR\s+REPLACE\s+)?((GLOBAL|LOCAL)\s+)?((TEMP|TEMPORARY|UNIQUE|TRANSIENT|EXTERNAL)\s+)?{_OBJ}\b", "CREATE"),
    (rf"\bALTER\s+{_OBJ}\b", "ALTER"),
    (r"\bRENAME\s+TABLE\b", "RENAME"),
    (r"\bGRANT\s+[\w\s,]+\s+ON\b", "GRANT"),
    (r"\bREVOKE\s+[\w\s,]+\s+ON\b", "REVOKE"),
    (r"\bATTACH\s+(DATABASE\s+)?['\"]", "ATTACH"),
    (r"\bDETACH\s+(DATABASE\s+)?\w", "DETACH"),
    (r"\bVACUUM\b", "VACUUM"),
    (r"\bREINDEX\b", "REINDEX"),
    (r"\bPRAGMA\s+[\w.]+\s*=", "PRAGMA write"),
    (r"\bCOPY\s+[\w.\"]+(\s*\([^)]*\))?\s+FROM\b", "COPY FROM"),
    (r"\bCOPY\s+INTO\b", "COPY INTO"),
    (r"\bLOAD\s+DATA\b", "LOAD DATA"),
    (r"\bUNLOAD\s*\(", "UNLOAD"),
    (r"\bCALL\s+[\w.]+\s*\(", "CALL"),
    (r"\bEXEC(UTE)?\s+(IMMEDIATE\b|sp_\w+|xp_\w+|@)", "EXEC"),
    # SELECT ... INTO <table> creates a table; SELECT ... INTO OUTFILE writes a file.
    (r"\bSELECT\b[^;]*?\bINTO\s+(TEMP(ORARY)?\s+|UNLOGGED\s+|OUTFILE\b|DUMPFILE\b)?[\w.\"`#@]", "SELECT INTO"),
]
WRITE_RE = [(re.compile(p, re.IGNORECASE | re.DOTALL), name) for p, name in WRITE_SQL]
SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|&\n]|\$\(|`")


def block(msg: str) -> None:
    print(f"vibe-data-sci guard_sql: {msg}", file=sys.stderr)
    sys.exit(2)


def command_words(cmd: str) -> list[str]:
    """First word of each shell segment, with leading VAR=value and common wrappers removed."""
    words = []
    for seg in SEGMENT_SPLIT.split(cmd):
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        while toks and (re.match(r"^\w+=", toks[0]) or toks[0] in ("sudo", "env", "exec", "nohup", "time", "command", "xargs", "uv", "run", "poetry", "pipx")):
            toks = toks[1:]
        if toks:
            words.append(os.path.basename(toks[0]))
    return words


def decide(hook: dict) -> None:
    if hook.get("tool_name") not in SHELL_TOOLS:
        return
    cmd = str((hook.get("tool_input") or {}).get("command", ""))
    for w in command_words(cmd):
        if w.lower() in DB_CLIS:
            block(
                f"database command-line tool '{w}' is not allowed. Run queries through the data-access "
                "skill's snapshot.py, which opens a read-only connection and saves a snapshot with its source record."
            )
    for rx, name in WRITE_RE:
        if rx.search(cmd):
            block(
                f"the command contains a {name} statement. Databases are read-only: only SELECT queries "
                "are allowed, and they run through snapshot.py."
            )


def main() -> None:
    try:
        hook = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)
    if state.hook_project(hook) is None:
        sys.exit(0)  # not a vibe-data-sci project
    try:
        decide(hook)
    except SystemExit:
        raise
    except Exception as e:  # fail closed inside a project
        block(f"internal error, blocking to stay safe: {type(e).__name__}: {e}")
    sys.exit(0)


if __name__ == "__main__":
    main()
