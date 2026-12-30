"""Measure a real model: can it write the queries, and does it flag the planted bugs when it reviews?

Each case is saved as soon as it finishes, so a stopped run resumes without repeating finished cases.
"""

import json
from pathlib import Path

from .checks import normalize
from .evaluate import mutate
from .llm import LLM, REVIEW_SCHEMA, REVIEW_SYSTEM, NoAnswer
from .pipeline import _request, solve
from .sandbox import RejectedSQL, run_select
from .spec import Task


def same_result(db_path: Path, task: Task, sql: str) -> bool:
    """Same rows as the reference query, whatever the order of rows and columns."""

    def rows(query: str) -> list[str] | None:
        columns, values = run_select(db_path, query)
        if sorted(columns) != sorted(task.columns):
            return None
        order = [columns.index(c) for c in task.columns]
        return sorted(repr([round(float(v), 2) if _is_number(v) else normalize(v) for v in (row[i] for i in order)]) for row in values)

    try:
        return rows(sql) == rows(task.reference_sql)
    except RejectedSQL:
        return False


def _is_number(value) -> bool:
    return not isinstance(value, bool) and hasattr(value, "__float__")


def _write_case(db_path: Path, task: Task, model: LLM) -> dict:
    asked = []

    class Recording:
        def ask(self, system, prompt, schema):
            answer = model.ask(system, prompt, schema)
            asked.append(answer)
            return answer

    outcome = solve(db_path, task, author=Recording(), reviewer=model)
    first = next(a["sql"] for a in asked)
    return {
        "first_attempt_correct": same_result(db_path, task, first),
        "final_correct": same_result(db_path, task, outcome.sql),
        "attempts": outcome.attempts,
        "ready_for_human": outcome.ready_for_human,
        "sql": outcome.sql,
        "blockers": outcome.blockers,
    }


def _review_case(task: Task, sql: str, model: LLM) -> dict:
    answer = model.ask(REVIEW_SYSTEM, f"{_request(task)}\n\nQuery:\n{sql}", REVIEW_SCHEMA)
    return {"flagged": bool(answer["blockers"]), "blockers": answer["blockers"]}


def cases(db_path: Path, tasks: list[Task], model: LLM):
    """(case id, function that runs it). Writing first, then reviewing the correct and the planted queries."""
    for task in tasks:
        yield f"write/{task.id}", lambda task=task: _write_case(db_path, task, model)
    for task in tasks:
        yield f"review-correct/{task.id}", lambda task=task: _review_case(task, task.reference_sql, model)
        for mutant in task.mutants:
            sql = mutate(task.reference_sql, mutant)
            yield f"review-bug/{task.id}/{mutant['name']}", lambda task=task, sql=sql: _review_case(task, sql, model)


def bench(db_path: Path, tasks: list[Task], model: LLM, out: Path) -> dict:
    results = json.loads(out.read_text()) if out.exists() else {}
    out.parent.mkdir(parents=True, exist_ok=True)
    for case_id, run_case in cases(db_path, tasks, model):
        if case_id in results:
            continue
        try:
            results[case_id] = run_case()
        except NoAnswer as error:
            results[case_id] = {"error": str(error)}
        out.write_text(json.dumps(results, indent=1) + "\n")
        print(case_id, flush=True)
    return results


def summary(results: dict) -> str:
    """Counts only: the sample is too small for percentages."""
    lines = []
    for prefix, label, key in [
        ("write/", "tasks correct on the first attempt", "first_attempt_correct"),
        ("write/", "tasks correct after repairs", "final_correct"),
        ("review-bug/", "planted bugs the reviewer flagged", "flagged"),
        ("review-correct/", "correct queries it flagged anyway", "flagged"),
    ]:
        group = [r for i, r in results.items() if i.startswith(prefix)]
        errors = sum("error" in r for r in group)
        line = f"{label}: {sum(bool(r.get(key)) for r in group)}/{len(group)}"
        lines.append(line + (f" ({errors} without an answer)" if errors else ""))
    return "\n".join(lines)
