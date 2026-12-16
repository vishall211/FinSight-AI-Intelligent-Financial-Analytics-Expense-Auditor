# Failure case · Highest-spending day

## What happened

When asked which day had the most spending, the agent could treat the question as a request to list transactions. It showed individual purchases instead of adding spending for each date.

The answer looked reasonable, but it answered a different question. The largest single purchase is not necessarily the day with the largest total.

## What changed

FinSight now groups the selected debit transactions by date, adds each day's amounts, and ranks the daily totals. Python calculates the totals from the statement rows, and the query plan is checked against the wording of the question.

## How to check the fix

Run the local evaluation:

```sh
.venv/bin/python Evaluation/run_local_eval.py
```

The `highest_spending_day` case checks that the sample's highest-spending date is **2026-11-04**, with **₹1,600.00** spent that day.

The broader generated ranking checks are in `Evaluation/run_query_checks.py`. These checks cover this failure and other examples, but they do not prove that every wording or CSV format will work.
