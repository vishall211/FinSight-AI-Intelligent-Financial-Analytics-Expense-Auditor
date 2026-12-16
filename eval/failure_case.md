# Failure case: peak spending day

## What went wrong

During a live question check, asking which day had the highest spending could be interpreted as a request to list transactions. The answer then showed individual purchases instead of adding spending for each date. A transaction list can look plausible while answering a different question.

## Why it mattered

The user asked for a comparison between days. The result must group all eligible debits by date, add each day's amount, then rank those totals. Showing the largest individual transaction is not equivalent.

## What changed

The query now groups selected rows by date and ranks the grouped totals. The model's proposed plan is grounded against the wording, and Python calculates the totals from the selected statement. A regression case checks the highest-spending date against independently known sample data.

## Evidence

Run `python eval/run_eval.py`. The `highest_spending_day` case checks that the sample's highest-spending date is 2026-11-04 with ₹1,600.00 in spending. The broader local query evaluator also exercises generated ranking phrasings. These checks cover this failure mode; they do not prove that every phrasing or CSV schema will be interpreted correctly.
