import shutil

import duckdb
import pytest

from vsql import data, spec
from vsql.bench import same_result
from vsql.checks import verify
from vsql.evaluate import evaluate, mutate
from vsql.pipeline import solve
from vsql.sandbox import RejectedSQL, run_select

TASKS = {t.id: t for t in spec.load_all()}


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    return data.build(tmp_path_factory.mktemp("db") / "bookstore.duckdb")


@pytest.mark.parametrize("task", TASKS.values(), ids=TASKS)
def test_correct_query_raises_no_alarm(db, task):
    assert verify(db, task, task.reference_sql) == []


def test_every_mutant_changes_the_answer(db):
    """A mutant that returns the same rows is not a bug, and would distort the score."""
    for task in TASKS.values():
        correct = sorted(map(repr, run_select(db, task.reference_sql)[1]))
        for mutant in task.mutants:
            wrong = sorted(map(repr, run_select(db, mutate(task.reference_sql, mutant))[1]))
            assert wrong != correct, f"{task.id}: {mutant['name']}"


def test_probes_catch_more_than_result_checks(db):
    cases = evaluate(db, list(TASKS.values()))["cases"]
    assert sum(c["static_and_probes"] for c in cases) >= sum(c["static"] for c in cases) > 0


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE orders",
        "SELECT 1; DELETE FROM orders",
        "UPDATE orders SET status = 'paid'",
        "SELECT * FROM read_csv('/etc/hosts')",
        "COPY orders TO 'out.csv'",
    ],
)
def test_sandbox_refuses(db, sql):
    with pytest.raises(RejectedSQL):
        run_select(db, sql)


class Scripted:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def ask(self, system, prompt, schema):
        self.prompts.append(prompt)
        return self.answers.pop(0)


def test_agent_repairs_a_query_the_checks_reject(db):
    task = TASKS["customers_without_orders"]
    bad = "SELECT customer_id FROM customers WHERE NOT is_test AND customer_id NOT IN (SELECT customer_id FROM orders)"
    author = Scripted({"sql": bad, "assumptions": []}, {"sql": task.reference_sql, "assumptions": []})
    reviewer = Scripted({"blockers": [], "remarks": []})
    outcome = solve(db, task, author, reviewer)
    assert outcome.ready_for_human and outcome.attempts == 2
    assert "expected keys are missing" in author.prompts[1]


def test_expected_values_are_not_sent_back_to_the_author(db):
    task = TASKS["monthly_net_revenue"]
    bad = task.reference_sql.replace("o.status = 'paid' AND ", "")
    author = Scripted({"sql": bad, "assumptions": []}, {"sql": task.reference_sql, "assumptions": []})
    solve(db, task, author, Scripted({"blockers": [], "remarks": []}))
    expected = str(run_select(db, task.totals["net_revenue_cents"])[1][0][0])
    assert "control" in author.prompts[1]
    assert expected not in author.prompts[1]


def test_reviewer_blocker_prevents_approval(db):
    task = TASKS["customers_without_orders"]
    author = Scripted(*[{"sql": task.reference_sql, "assumptions": []}] * 2)
    reviewer = Scripted(*[{"blockers": ["ambiguous"], "remarks": []}] * 2)
    assert not solve(db, task, author, reviewer, max_attempts=2).ready_for_human


def test_probe_catches_a_bug_the_data_does_not_show(db, tmp_path):
    """Without any cancelled-only customer, a paid-orders-only filter returns the right rows today."""
    copy = tmp_path / "latent.duckdb"
    shutil.copy(db, copy)
    con = duckdb.connect(str(copy))
    con.execute("DELETE FROM order_items WHERE order_id BETWEEN 3001 AND 3005")
    con.execute("DELETE FROM orders WHERE order_id BETWEEN 3001 AND 3005")
    con.execute("DELETE FROM customers WHERE customer_id BETWEEN 361 AND 365")
    con.close()
    task = TASKS["customers_without_orders"]
    wrong = mutate(task.reference_sql, next(m for m in task.mutants if m["name"] == "only paid orders considered"))
    assert verify(copy, task, wrong, probes=False) == []
    assert [f.check for f in verify(copy, task, wrong)] == ["probe:cancelled_order_is_still_an_order"]


def test_text_in_a_numeric_column_is_a_finding_not_a_crash(db):
    findings = verify(db, TASKS["monthly_net_revenue"], "SELECT 'a' AS month, 'b' AS net_revenue_cents")
    assert [f.check for f in findings] == ["type"]


def test_a_month_returned_as_a_timestamp_is_still_that_month(db):
    task = TASKS["monthly_net_revenue"]
    sql = task.reference_sql.replace("::DATE AS month", " AS month")
    assert sql != task.reference_sql
    assert verify(db, task, sql) == []
    assert same_result(db, task, sql)


def test_sandbox_limits_time_and_rows(db):
    with pytest.raises(RejectedSQL, match="more than 10 rows"):
        run_select(db, "SELECT * FROM range(11)", max_rows=10)
    with pytest.raises(RejectedSQL):
        run_select(db, "SELECT count(*) FROM range(100000000000) a WHERE hash(a.range) % 7 = 1", timeout_seconds=0.2)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
def test_a_non_finite_number_is_a_finding(db, value):
    """Every comparison with NaN is false, so it would pass the sign and control total checks."""
    task = TASKS["monthly_net_revenue"]
    sql = f"SELECT month, '{value}'::DOUBLE AS net_revenue_cents FROM ({task.reference_sql})"
    assert "non_finite" in [f.check for f in verify(db, task, sql, probes=False)]


def test_a_non_finite_number_that_appears_after_a_probe_is_a_finding(db):
    task = TASKS["monthly_net_revenue"]
    sql = (
        "SELECT month, CASE WHEN EXISTS (SELECT 1 FROM orders WHERE order_id >= 900000) THEN 'nan'::DOUBLE "
        f"ELSE net_revenue_cents END AS net_revenue_cents FROM ({task.reference_sql})"
    )
    assert verify(db, task, sql, probes=False) == []
    assert {f.check for f in verify(db, task, sql)} == {f"probe:{p['name']}" for p in task.probes}
