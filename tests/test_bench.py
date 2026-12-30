import json
from types import SimpleNamespace

import pytest
from test_vsql import TASKS

from vsql import data
from vsql.bench import bench, same_result, summary
from vsql.llm import BudgetExceeded, Claude, Meter, NoAnswer


@pytest.fixture(scope="session")
def db(tmp_path_factory):
    return data.build(tmp_path_factory.mktemp("bench") / "bookstore.duckdb")


class FakeClient:
    """Stands in for the SDK client and records which endpoint was called with what."""

    def __init__(self, stop_reason="end_turn"):
        self.calls, self.stop_reason = [], stop_reason
        self.messages = SimpleNamespace(create=lambda **kw: self._answer("messages", kw))
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self._answer("beta", kw)))

    def _answer(self, endpoint, request):
        self.calls.append((endpoint, request))
        return SimpleNamespace(
            model=request["model"],
            stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500),
            content=[SimpleNamespace(type="text", text='{"blockers": [], "remarks": []}')],
        )


def test_fallback_is_only_sent_to_models_that_take_it():
    for model, fallback, endpoint in [
        ("claude-opus-5-6", True, "beta"),
        ("claude-haiku-5-5", True, "messages"),
        ("claude-opus-5-6", False, "messages"),
    ]:
        client = FakeClient()
        Claude(model, client=client, fallback=fallback).ask("s", "p", {})
        assert client.calls[0][0] == endpoint
        assert ("fallbacks" in client.calls[0][1]) == (endpoint == "beta")


def test_spend_is_counted_even_without_an_answer():
    meter = Meter(limit_usd=1.0)
    with pytest.raises(NoAnswer):
        Claude("claude-sonnet-5-6", meter=meter, client=FakeClient("refusal")).ask("s", "p", {})
    assert meter.usd == pytest.approx(0.007)


def test_no_call_is_made_that_could_pass_the_limit():
    client = FakeClient()
    with pytest.raises(BudgetExceeded):
        Claude("claude-opus-5-6", meter=Meter(limit_usd=0.10), client=client).ask("s", "p", {})
    assert client.calls == []


class Reference:
    """Writes the reference query and flags any query that differs from it."""

    def __init__(self):
        self.calls = 0

    def ask(self, system, prompt, schema):
        self.calls += 1
        task = next(t for t in TASKS.values() if t.question in prompt)
        if "sql" in schema["properties"]:
            return {"sql": task.reference_sql, "assumptions": []}
        wrong = not prompt.endswith(task.reference_sql)
        return {"blockers": ["differs"] if wrong else [], "remarks": []}


def test_bench_counts_and_resumes_without_asking_again(db, tmp_path):
    out, model = tmp_path / "results.json", Reference()
    report = summary(bench(db, list(TASKS.values()), model, out))
    bugs = sum(len(t.mutants) for t in TASKS.values())
    assert "tasks correct on the first attempt: 5/5" in report
    assert f"planted bugs the reviewer flagged: {bugs}/{bugs}" in report
    assert "correct queries it flagged anyway: 0/5" in report
    calls = model.calls
    assert bench(db, list(TASKS.values()), model, out) == json.loads(out.read_text())
    assert model.calls == calls


def test_a_wrong_query_is_not_the_same_result(db):
    task = TASKS["customers_without_orders"]
    assert same_result(db, task, task.reference_sql)
    assert not same_result(db, task, "SELECT customer_id FROM customers")
    assert not same_result(db, task, "not sql")
