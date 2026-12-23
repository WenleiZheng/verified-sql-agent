"""Mutation benchmark: plant known bugs in correct queries and count how many each layer catches."""

from pathlib import Path

from .checks import verify
from .spec import Task

LAYERS = {
    "runs_without_error": "only execution",
    "static": "execution + result checks",
    "static_and_probes": "execution + result checks + probes",
}


def mutate(reference: str, mutant: dict) -> str:
    """Apply the replacements of one mutant. Fail loudly if one no longer matches."""
    sql = reference
    for old, new in mutant["replace"]:
        if old not in sql:
            raise ValueError(f"mutant {mutant['name']!r}: {old!r} not found")
        sql = sql.replace(old, new)
    return sql


def evaluate(db_path: Path, tasks: list[Task]) -> dict:
    cases, false_alarms = [], []
    for task in tasks:
        if findings := verify(db_path, task, task.reference_sql):
            false_alarms.append((task.id, [f.check for f in findings]))
        for mutant in task.mutants:
            sql = mutate(task.reference_sql, mutant)
            static = verify(db_path, task, sql, probes=False)
            full = verify(db_path, task, sql)
            cases.append(
                {
                    "task": task.id,
                    "mutant": mutant["name"],
                    "runs_without_error": any(f.check == "execution" for f in static),
                    "static": bool(static),
                    "static_and_probes": bool(full),
                    "findings": sorted({f.check for f in full}),
                }
            )
    return {"cases": cases, "false_alarms": false_alarms}


def report(result: dict) -> str:
    cases = result["cases"]
    lines = [f"{len(cases)} planted bugs, {len(result['false_alarms'])} false alarms on the correct queries", ""]
    lines += ["| layer | bugs caught |", "|---|---|"]
    for key, label in LAYERS.items():
        caught = sum(c[key] for c in cases)
        lines.append(f"| {label} | {caught}/{len(cases)} ({caught / len(cases):.0%}) |")
    missed = [f"- {c['task']}: {c['mutant']}" for c in cases if not c["static_and_probes"]]
    lines += ["", "Not caught:", *(missed or ["- none"])]
    return "\n".join(lines)
