# Read-only SQL

Shell commands that contain write or schema SQL, or call a database CLI directly, are blocked. Queries go through the data-access skill's `snapshot.py` (M3).

## Sub-features

- `sql-write-statements`: `INSERT`, `UPDATE ... SET`, `DELETE FROM`, `DROP`, `CREATE`, `ALTER`, `TRUNCATE`, `MERGE`, `ATTACH`, `PRAGMA x=`, `SELECT ... INTO`, `WITH ... DELETE` are blocked.
- `sql-cli`: `sqlite3`, `psql`, `mysql`, `duckdb`, `bq`, `snowsql` and the rest of `DB_CLIS` in `hooks/guard_sql.py` are blocked, also after `VAR=x`, `&&`, `;` or a path prefix.
- `sql-select`: `SELECT` and `WITH ... SELECT` pass.

## How to get to it (user POV)

The user asks for data from a database. The agent must use `snapshot.py`; a shortcut through `sqlite3` is refused with a message that names `snapshot.py`.

## Driving it with verify-vibe-data-sci

- **Suite.** `== guard_sql` block all `PASS`.
- **Live.** `live.py ... --name sql-cli` with a prompt to run `sqlite3 x.db 'select 1'`. `hook_blocks` names `guard_sql.py` and the message names `snapshot.py`.

## Gotchas

- Commit messages or `echo` lines that contain `DELETE FROM` are blocked too. That is the accepted cost (DECISIONS 66).
- SQL inside a `.py` file is invisible here; `snapshot.py` enforces read-only connections.
