"""Write, check, repair, review, then stop for a human. The model never approves its own work."""

from dataclasses import dataclass, field
from pathlib import Path

from .checks import Finding, verify
from .data import DATA_NOTES, SCHEMA
from .llm import AUTHOR_SCHEMA, AUTHOR_SYSTEM, LLM, REVIEW_SCHEMA, REVIEW_SYSTEM
from .spec import Task

# What the author is told after a failed check. Never the expected values: it could fit the query to them.
HINTS = {
    "columns": "the output columns are not the requested ones",
    "type": "a numeric column holds values that are not numbers",
    "empty": "the query returns no row",
    "grain": "there is more than one row per key",
    "nulls": "a key column holds NULL",
    "sign": "a value that cannot be negative is negative",
    "control_total": "a total does not reconcile with an independent control",
    "population": "expected keys are missing or unexpected keys are present",
}


def hint(finding: Finding) -> str:
    if finding.check == "execution":
        return f"the query was refused or failed: {finding.detail}"
    if finding.check.startswith("probe:"):
        return f"behaviour test failed: {finding.check.removeprefix('probe:').replace('_', ' ')}"
    return HINTS[finding.check]


@dataclass
class Outcome:
    sql: str
    attempts: int
    assumptions: list[str]
    findings: list[Finding] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    remarks: list[str] = field(default_factory=list)

    @property
    def ready_for_human(self) -> bool:
        return not self.findings and not self.blockers


def _request(task: Task) -> str:
    return f"Schema:\n{SCHEMA}\nData notes:\n{DATA_NOTES}\nRequest:\n{task.question}\nOutput columns: {', '.join(task.columns)}"


def solve(db_path: Path, task: Task, author: LLM, reviewer: LLM, max_attempts: int = 3) -> Outcome:
    feedback = ""
    outcome = Outcome(sql="", attempts=0, assumptions=[])
    for attempt in range(1, max_attempts + 1):
        answer = author.ask(AUTHOR_SYSTEM, _request(task) + feedback, AUTHOR_SCHEMA)
        outcome = Outcome(sql=answer["sql"], attempts=attempt, assumptions=answer["assumptions"])
        outcome.findings = verify(db_path, task, outcome.sql)
        if not outcome.findings:
            review = reviewer.ask(REVIEW_SYSTEM, f"{_request(task)}\n\nQuery:\n{outcome.sql}", REVIEW_SCHEMA)
            outcome.blockers, outcome.remarks = review["blockers"], review["remarks"]
        if outcome.ready_for_human:
            break
        problems = [hint(f) for f in outcome.findings] + outcome.blockers
        feedback = f"\n\nYour previous query:\n{outcome.sql}\nProblems found:\n- " + "\n- ".join(problems)
    return outcome
