"""A task: the request, plus what the requester can state about a correct answer without writing it."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

TASKS_DIR = Path(__file__).parent / "tasks"


@dataclass(frozen=True)
class Task:
    id: str
    question: str
    columns: list[str]
    grain: list[str]
    reference_sql: str
    mutants: list[dict]
    totals: dict[str, str] = field(default_factory=dict)  # column -> SQL returning its expected sum
    keys_sql: str | None = None  # SQL returning every expected grain key
    non_negative: list[str] = field(default_factory=list)
    probes: list[dict] = field(default_factory=list)


def load(path: Path) -> Task:
    return Task(**yaml.safe_load(path.read_text()))


def load_all(directory: Path = TASKS_DIR) -> list[Task]:
    return [load(p) for p in sorted(directory.glob("*.yaml"))]
