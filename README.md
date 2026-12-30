# verified-sql-agent

A text-to-SQL agent that has to prove its query before a human approves it.

A wrong query usually runs without error and returns plausible numbers. This project treats the model's SQL
as untrusted until it has passed checks that do not depend on the model, and measures how much those checks catch.

## Pipeline

1. **Author** (model) writes one `SELECT` from the request, the schema and data notes.
2. **Sandbox** runs it: single statement, read-only, no file or network access, time and row limits.
3. **Result checks**: columns, one row per key, NULL keys, signs, control totals, expected population.
4. **Probes**: add a row whose effect is known (a sale at 23:59:59 on the last day, a cancelled order, two
   shipments for one order) to a copy of the database and check how the result moves.
5. **Reviewer** (model) tries to show the query is wrong.
6. **Human** approves. Nothing is saved without that.

Failed checks go back to the author, but the expected values do not, so it cannot fit the query to them.

## Benchmark

22 bugs are planted by hand in correct queries. Every one changes the result on the test data.

| layer | bugs caught |
|---|---|
| only execution | 0/22 (0%) |
| execution + result checks | 20/22 (91%) |
| execution + result checks + probes | 20/22 (91%) |

No false alarm on the 5 correct queries. Reproduce with `vsql eval` (no model or key needed).

**The two misses** are both about an average: the median reported instead of the mean, and quantity left out of
the order value. An average has no control total to reconcile against.

**Probes add nothing on this data**, because the data already exercises each trap. They matter when it does not:
remove the customers whose only order was cancelled, and a paid-orders-only filter returns the right rows and
passes every result check, while the probe still fails it (`test_probe_catches_a_bug_the_data_does_not_show`).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
vsql eval
vsql check monthly_net_revenue my_query.sql   # check your own query
```

With a model (uses your own Claude API credentials, and costs money):

```bash
pip install -e ".[llm]"
export ANTHROPIC_API_KEY=...
vsql run monthly_net_revenue
```

To measure a model on the five tasks and the planted bugs, with a spending limit:

```bash
vsql bench --model claude-haiku-5-5 --max-usd 1
```

It writes every answer to `results/`, resumes where it stopped, and reports counts: tasks whose result matches
the reference query, planted bugs the reviewer flagged, and correct queries it flagged anyway. "Flagged" means
the reviewer raised a blocker, not that the blocker names the planted bug; read the saved text for that.

## Limits

- The data is synthetic (a fictional bookstore), and small.
- The tasks, checks and planted bugs have the same author. The score shows what these kinds of check can catch,
  not how often a real model makes these mistakes.
- The model path is tested with a scripted stand-in only. It has not been run against the live API, and the
  reviewer's detection rate is not measured.
- Someone has to write the control totals and probes for each request. They state facts about the answer, not
  the query, but they are not free.
- A query that passes is not proven correct. It has only survived these checks.

## Next

Measure on the live model: first-attempt success, repairs, and which of the 22 bugs the reviewer finds.
