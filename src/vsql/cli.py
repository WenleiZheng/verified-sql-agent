"""`vsql eval`, `vsql check TASK FILE.sql`, `vsql run TASK`."""

import argparse
import sys
from pathlib import Path

from . import data, spec
from .checks import verify
from .evaluate import evaluate, report

DB = Path("build/bookstore.duckdb")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vsql")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("eval", help="run the mutation benchmark (no model needed)")
    check = commands.add_parser("check", help="check a query you wrote (no model needed)")
    check.add_argument("task")
    check.add_argument("sql_file", type=Path)
    run = commands.add_parser("run", help="let the model write the query, then ask you to approve it")
    run.add_argument("task")
    run.add_argument("--out", type=Path, default=Path("approved"))
    args = parser.parse_args(argv)

    tasks = {t.id: t for t in spec.load_all()}
    if args.command != "eval" and args.task not in tasks:
        parser.error(f"unknown task {args.task!r}; choose from {', '.join(tasks)}")
    data.build(DB)

    if args.command == "eval":
        result = evaluate(DB, list(tasks.values()))
        print(report(result))
        return 1 if result["false_alarms"] else 0

    task = tasks[args.task]
    if args.command == "check":
        findings = verify(DB, task, args.sql_file.read_text())
        for finding in findings:
            print(f"{finding.check}: {finding.detail}")
        print(f"{len(findings)} finding(s)")
        return 1 if findings else 0

    from .llm import Claude
    from .pipeline import solve

    model = Claude()
    outcome = solve(DB, task, author=model, reviewer=model)
    print(f"Attempts: {outcome.attempts}\n\n{outcome.sql}\n")
    for title, items in [
        ("Assumptions", outcome.assumptions),
        ("Check findings", [f"{f.check}: {f.detail}" for f in outcome.findings]),
        ("Reviewer blockers", outcome.blockers),
        ("Reviewer remarks", outcome.remarks),
    ]:
        if items:
            print(f"{title}:\n- " + "\n- ".join(items))
    if not outcome.ready_for_human:
        print("Not offered for approval: problems remain.")
        return 1
    if input("Approve and save this query? [y/N] ").strip().lower() != "y":
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{task.id}.sql").write_text(outcome.sql + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
