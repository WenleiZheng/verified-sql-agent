"""Deterministic checks. None of them reads the reference query.

Static checks look at the result: shape, grain, nulls, signs, control totals, expected keys.
Probes are metamorphic tests: add a row whose effect is known, run the query again, compare.
"""

import math
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from numbers import Number
from pathlib import Path

import duckdb

from .sandbox import RejectedSQL, run_select
from .spec import Task


@dataclass(frozen=True)
class Finding:
    check: str
    detail: str  # for the human; may quote expected values, so it is not sent back to the model


def _column(columns: list[str], rows: list[tuple], name: str) -> list:
    index = columns.index(name)
    return [r[index] for r in rows]


def normalize(value):
    """A timestamp at midnight and a date name the same day; the request does not fix which type a month has."""
    if isinstance(value, datetime) and value.time() == time.min:
        return value.date()
    return value


def _total(columns: list[str], rows: list[tuple], name: str) -> float:
    return sum(v or 0 for v in _column(columns, rows, name))


def _non_finite(columns: list[str], rows: list[tuple]) -> list[str]:
    """Columns that hold NaN or infinity. Every comparison with NaN is false, so the sum checks cannot see it."""
    return [c for c in columns if any(isinstance(v, (float, Decimal)) and not math.isfinite(v) for v in _column(columns, rows, c))]


def static_checks(db_path: Path, task: Task, columns: list[str], rows: list[tuple]) -> list[Finding]:
    if sorted(columns) != sorted(task.columns):
        return [Finding("columns", f"expected {task.columns}, got {columns}")]
    # A model can return text where a number belongs; say so instead of failing on the arithmetic below.
    for name in [*task.totals, *task.non_negative, *(p["column"] for p in task.probes if "column" in p)]:
        if not all(v is None or isinstance(v, Number) for v in _column(columns, rows, name)):
            return [Finding("type", f"{name} is not numeric")]
    findings = []
    if broken := _non_finite(columns, rows):
        findings.append(Finding("non_finite", f"NaN or infinity in {broken}"))
    keys = [tuple(map(normalize, key)) for key in zip(*(_column(columns, rows, c) for c in task.grain), strict=True)] if rows else []
    if not rows:
        findings.append(Finding("empty", "the query returned no row"))
    if len(keys) != len(set(keys)):
        findings.append(Finding("grain", f"{len(keys) - len(set(keys))} duplicated {task.grain}"))
    if any(None in k for k in keys):
        findings.append(Finding("nulls", f"NULL in the key {task.grain}"))
    for name in task.non_negative:
        if any(v is not None and v < 0 for v in _column(columns, rows, name)):
            findings.append(Finding("sign", f"negative value in {name}"))
    for name, control_sql in task.totals.items():
        expected = run_select(db_path, control_sql)[1][0][0]
        actual = _total(columns, rows, name)
        if abs(actual - expected) > 0.5:
            findings.append(Finding("control_total", f"sum({name}) is {actual}, the control query gives {expected}"))
    if task.keys_sql:
        expected_keys = {tuple(map(normalize, key)) for key in run_select(db_path, task.keys_sql)[1]}
        missing, extra = expected_keys - set(keys), set(keys) - expected_keys
        if missing or extra:
            findings.append(Finding("population", f"{len(missing)} expected keys missing, {len(extra)} unexpected"))
    return findings


def probe_checks(db_path: Path, task: Task, sql: str, columns: list[str], rows: list[tuple]) -> list[Finding]:
    findings = []
    with tempfile.TemporaryDirectory() as tmp:
        for probe in task.probes:
            copy = Path(tmp) / "probe.duckdb"
            shutil.copy(db_path, copy)
            con = duckdb.connect(str(copy))
            con.execute(probe["setup"])
            con.close()
            try:
                new_columns, new_rows = run_select(copy, sql)
            except RejectedSQL as error:
                findings.append(Finding(f"probe:{probe['name']}", f"query failed after the probe: {error}"))
                continue
            finally:
                wal = copy.with_name(copy.name + ".wal")
                wal.unlink(missing_ok=True)
            if broken := _non_finite(new_columns, new_rows):
                findings.append(Finding(f"probe:{probe['name']}", f"NaN or infinity in {broken} after the probe"))
                continue
            if probe["expect"] == "unchanged":
                if sorted(map(repr, new_rows)) != sorted(map(repr, rows)):
                    findings.append(Finding(f"probe:{probe['name']}", "the result changed and should not have"))
            else:
                name, amount = probe["column"], probe["delta"]
                moved = _total(new_columns, new_rows, name) - _total(columns, rows, name)
                if abs(moved - amount) > 0.5:
                    findings.append(Finding(f"probe:{probe['name']}", f"sum({name}) moved by {moved}, expected {amount}"))
    return findings


def verify(db_path: Path, task: Task, sql: str, probes: bool = True) -> list[Finding]:
    """All deterministic findings for one query. An empty list means nothing was caught, not that it is right."""
    try:
        columns, rows = run_select(db_path, sql)
    except RejectedSQL as error:
        return [Finding("execution", str(error))]
    findings = static_checks(db_path, task, columns, rows)
    if probes and not any(f.check in ("columns", "type") for f in findings):
        findings += probe_checks(db_path, task, sql, columns, rows)
    return findings
