"""`vsql eval`, `vsql check TASK FILE.sql`, `vsql run TASK`, `vsql bench`."""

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
    run.add_argument("--model", default=None)
    bench = commands.add_parser("bench", help="measure a model on the tasks and planted bugs (costs money)")
    bench.add_argument("--model", required=True)
    bench.add_argument("--max-usd", type=float, default=1.0, help="stop before a call could take the spend past this")
    bench.add_argument("--out", type=Path, help="results file; an existing one is resumed")
    args = parser.parse_args(argv)

    tasks = {t.id: t for t in spec.load_all()}
    if args.command in ("check", "run") and args.task not in tasks:
        parser.error(f"unknown task {args.task!r}; choose from {', '.join(tasks)}")
    data.build(DB)

    if args.command == "eval":
        result = evaluate(DB, list(tasks.values()))
        print(report(result))
        return 1 if result["false_alarms"] else 0

    if args.command == "bench":
        from .bench import bench, summary
        from .llm import BudgetExceeded, Claude, Meter

        meter = Meter(args.max_usd)
        # no fallback: the numbers must belong to the model that was asked
        model = Claude(args.model, meter=meter, fallback=False)
        out = args.out or Path("results") / f"{args.model}.json"
        try:
            print(f"\n{summary(bench(DB, list(tasks.values()), model, out))}")
            return 0
        except BudgetExceeded as error:
            print(f"Stopped: {error}. Run again to resume from {out}.")
            return 1
        finally:
            print(f"This run: {meter.input_tokens} input, {meter.output_tokens} output tokens, ${meter.usd:.4f}")

    task = tasks[args.task]
    if args.command == "check":
        findings = verify(DB, task, args.sql_file.read_text())
        for finding in findings:
            print(f"{finding.check}: {finding.detail}")
        print(f"{len(findings)} finding(s)")
        return 1 if findings else 0

    from .llm import MODEL, Claude
    from .pipeline import solve

    model = Claude(args.model or MODEL)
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
