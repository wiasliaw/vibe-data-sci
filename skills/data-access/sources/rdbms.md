# Relational databases: SQLite, PostgreSQL, MySQL

Status: SQLite is tested. PostgreSQL and MySQL are implemented but not verified on a real server.

## SQLite

```sh
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/estimate_size.py --source-type sqlite --location /path/db.sqlite --sql "SELECT ..." 
<py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type sqlite --location /path/db.sqlite --sql "SELECT ..."
```

The connection opens with `file:<path>?mode=ro` and sets `PRAGMA query_only = ON`, so the database file does not change.

## PostgreSQL, MySQL

1. Ask the user to put the connection URL in an environment variable, for example `export PG_URL='postgresql+psycopg://user@host/db'`. The password must not appear in the conversation or in a command.
2. Ask the user whether the account is read-only. If it is not, stop and ask the user for a read-only account.
3. The project interpreter needs `sqlalchemy` and a driver (`psycopg` or `pymysql`). When they are missing, ask the user to install them.
4. Fetch:

   ```sh
   <py> ${CLAUDE_PLUGIN_ROOT}/skills/data-access/scripts/snapshot.py --name <name> --source-type postgres --location <description of the database> --url-env PG_URL --sql "SELECT ..."
   ```

`snapshot.py` sets `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY` on PostgreSQL, and `SET SESSION TRANSACTION READ ONLY` on MySQL. The `location` of the source record records only `env:<variable name>`, not the URL.

## Writing the query

- Only one `SELECT` or `WITH ... SELECT`. Multiple statements, write statements and `SELECT ... INTO` are all refused.
- When the result is too big (`estimate_size.py` returns `aggregate`), first aggregate in the database with `GROUP BY` for the profile, and sample with `--sample-frac` when you need row-level data.
- Put the filters in the SQL; do not fetch the whole table and filter it in pandas. Reason: this reduces the data transfer and the database load.
