# FinSight milestones

## Milestone 01 · CSV audit

- Added a synthetic statement, an upload template, and a guide to the required and optional columns.
- Built a Python audit that validates CSVs, calculates spending, flags possible duplicate charges, and links refunds.
- Added a welcome menu to run the sample or audit your own CSV.
- Verified the sample gross spending of ₹9,597.25 and one duplicate group. A CSV with just four required columns also runs.

## Upcoming milestones

| Milestone | Status | Scope |
| --- | --- | --- |
| 02. Agent and upload flow | Planned | Connect the audit to LangGraph and MCP, then add CSV upload and Langfuse tracing. |
| 03. Evaluation and demo | Planned | Check known answers, document a failure and fix, and prepare the demo. |

## Decisions

- Require date, description, amount, and debit or credit type. Use optional fields for transaction references, time, merchant, payment method, account nickname, currency, and transaction kind.
- Link a refund or reversal to the original purchase when its reference is available. Blank currency defaults to INR.
- Keep categories out of the upload CSV so FinSight can assign them during the audit.
- Preserve raw debit and credit totals. Exclude explicitly marked internal transfers from gross spending and flag potential duplicates for review.
- Keep the audit on the Python standard library. Store amounts in paise so totals stay exact.
- Use simple category rules and put unfamiliar transactions in `Uncategorized`.
- Use synthetic transactions for the demo and evaluation. See [data sources](data-sources.md) for the earlier public dataset review.
