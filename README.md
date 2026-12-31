# verified-sql-agent

[![ci](https://github.com/WenleiZheng/verified-sql-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/WenleiZheng/verified-sql-agent/actions/workflows/ci.yml)

A wrong SQL query usually runs without error and returns plausible numbers. This is a text-to-SQL agent that treats
the model's query as untrusted until it passes checks that do not depend on the model, then asks a human to approve it.

![Which of 22 planted SQL bugs are caught by execution alone and by result checks](docs/benchmark.png)

## In 30 seconds

| | |
|---|---|
| **Problem** | A wrong SQL query usually runs without error and returns plausible numbers. |
| **Approach** | Treat the model's query as untrusted: sandbox, result checks and behaviour probes, then human approval. |
| **Finding** | Execution alone catches 0 of 22 planted bugs; the checks catch 20. The two misses are about an average. |
| **Limit** | Synthetic data, bugs written by the same author, and no run against a live model yet. |

## Result

22 bugs are planted by hand in 5 correct queries. Every one changes the result on the test data.

| layer | bugs caught |
|---|---|
| only execution | 0/22 (0%) |
| execution + result checks | 20/22 (91%) |
| execution + result checks + probes | 20/22 (91%) |

No false alarm on the 5 correct queries. `vsql eval` reproduces the table without a model or a key.

This measures the checks, not a model: the agent has **not been run against a live model API**, so there is no
claim here about how often a model writes a correct query or how many bugs its reviewer finds.

- **The two misses** are about an average: the median reported instead of the mean, and quantity left out of the
  order value. An average has no control total to reconcile against.
- **Probes add nothing on this data**, because the data already exercises each trap. They matter when it does not:
  remove the customers whose only order was cancelled, and a paid-orders-only filter returns the right rows and
  passes every result check, while the probe still fails it (`test_probe_catches_a_bug_the_data_does_not_show`).

## How it works

```mermaid
flowchart LR
    A[author model] --> S[sandbox] --> C[result checks] --> P[probes] --> R[reviewer model] --> H[human approval]
    S -. failure .-> A
    C -. failure .-> A
    P -. failure .-> A
    R -. blocker .-> A
```

1. The **author** writes one `SELECT` from the request, the schema and data notes.
2. The **sandbox** runs it: a single statement, read-only, no file or network access, time and row limits.
3. **Result checks**: columns, numeric types, finite numbers, one row per key, NULL keys, signs, control totals, expected keys.
4. **Probes** add rows whose effect is known (a sale at 23:59:59 on the last day, a cancelled order, two shipments
   for one order) to a copy of the database and check how the result moves.
5. The **reviewer** tries to show the query is wrong.
6. A **human** approves. `vsql run` saves nothing without that.

A task is a YAML file (`src/vsql/tasks/`): the request, control queries, probes, a reference query and its planted
bugs. The checks never read the reference query.

## Run it

Python 3.11 or later.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
vsql eval
```

Check a query you wrote against a task (exits 1 and lists the findings):

```bash
echo "SELECT customer_id FROM customers WHERE NOT is_test
      AND customer_id NOT IN (SELECT customer_id FROM orders)" > query.sql
vsql check customers_without_orders query.sql
```

The two commands below call the Claude API with your own credentials and cost money. They are covered by tests with
a stand-in client but have never been run against the real service.

```bash
pip install -e ".[llm]"
export ANTHROPIC_API_KEY=...
vsql run monthly_net_revenue                        # write, check, review, ask for approval
vsql bench --model claude-haiku-5-5 --max-usd 1     # measure a model, with a spending limit
```

`vsql bench` saves each finished case to `results/`, resumes where it stopped, and reports counts: tasks whose
result matches the reference query, planted bugs the reviewer flagged, and correct queries it flagged anyway.
"Flagged" means the reviewer raised a blocker, not that the blocker names the planted bug.

## Design decisions

- **The author is told which check failed, never the expected value.** Otherwise it could fit the query to the
  control total.
- **Deterministic checks run before the reviewer.** They are cheap, repeatable and testable; the reviewer only
  sees queries that already pass them.
- **Probes test behaviour on added rows**, so they can fail a query whose result is right on today's data.
- **The spending limit is checked before each call**, using a worst-case estimate, not after the money is spent.

## Limitations

- The data is synthetic (a fictional bookstore) and small.
- The tasks, checks and planted bugs have the same author. The score shows what these kinds of check can catch,
  not how often a model makes these mistakes.
- Someone has to write the control totals and probes for each request. They state facts about the answer, not the
  query, but they are not free.
- Control totals compare only the grand sum of a column. A result with the values of two months swapped passes
  every check.
- All 20 caught bugs are flagged by a hand-written control total or population query (expected keys), and these
  queries largely restate the reference query. So 20/22 assumes someone can write them. The probes, also written by
  hand, catch 13 of the 22 on their own.
- A query that passes is not proven correct. It has only survived these checks.
- Next step: measure on a live model (first-attempt success, repairs, reviewer detection rate).
