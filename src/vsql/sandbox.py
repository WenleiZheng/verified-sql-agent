"""Run SQL written by a model: one SELECT, read-only, no file or network access, bounded in time."""

import threading
from pathlib import Path

import duckdb


class RejectedSQL(Exception):
    """The statement was refused or failed to run."""


def run_select(db_path: Path, sql: str, timeout_seconds: float = 10.0, max_rows: int = 100_000) -> tuple[list[str], list[tuple]]:
    """Return (column names, rows) for a single SELECT statement."""
    con = duckdb.connect(str(db_path), read_only=True, config={"enable_external_access": False})
    timer = threading.Timer(timeout_seconds, con.interrupt)
    try:
        statements = con.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise RejectedSQL("exactly one SELECT statement is allowed")
        timer.start()
        cursor = con.execute(statements[0])
        columns = [d[0].lower() for d in cursor.description]
        rows = cursor.fetchmany(max_rows + 1)
        if len(rows) > max_rows:
            raise RejectedSQL(f"more than {max_rows} rows")
        return columns, rows
    except duckdb.Error as error:
        raise RejectedSQL(str(error)) from error
    finally:
        timer.cancel()
        con.close()
