# FinSight milestones

## Milestone 01 · CSV audit

- Added a synthetic statement, an upload template, and a guide to the required and optional columns.
- Built a Python audit that validates CSVs, calculates spending, flags possible duplicate charges, and links refunds.
- Added a welcome menu to run the sample or audit your own CSV.
- Verified the sample gross spending of ₹9,597.25 and one duplicate group. A CSV with just four required columns also runs.

## Milestone 02 · Ask the agent

- Added option 3 to ask about the sample or a personal CSV.
- Select the sample at launch. Option 2 switches to your CSV, and option 3 uses whichever file is selected.
- Connected Ollama and LangGraph to three local FastMCP tools for totals, categories, and duplicate checks.
- Verified that the read-only Filesystem MCP server feeds the audit tools. Checked the November total, category breakdown, and duplicate count against the sample.
- Ran the November question against Qwen3 4B in Ollama. The agent selected `monthly_burn` and returned ₹3,623.50.
- Added optional Langfuse tracing for the bundled sample. A local collector received the sample tool trace with a session ID and received no trace for a file selected by path.
- Routed common “where did I spend the most?” questions directly to the category tool.
- Routed common spending and income questions to the totals tool. Added inclusive date ranges and kept income separate from refunds and transfers.
- Added a shared statement query so the agent can combine filters, compare periods, count transactions, and list matching rows. Ollama interprets the question and Python calculates the result.
- Route highest-spending month, day, and hour questions directly to Python. Verified the sample answers, including the untimed debit excluded from the hourly comparison.
- Fixed rankings by day, month, and hour so questions about peak spending use grouped totals across the statement. Time comparisons report missing timestamps.

## Milestone 03 · Evaluation and demo

Next, build the evaluation dataset, document a failure and fix, and prepare the demo.

## Decisions

- Require date, description, amount, and debit or credit type. Use optional fields for transaction references, time, merchant, payment method, account nickname, currency, and transaction kind.
- Link a refund or reversal to the original purchase when its reference is available. Blank currency defaults to INR.
- Keep categories out of the upload CSV so FinSight can assign them during the audit.
- Preserve raw debit and credit totals. Exclude explicitly marked internal transfers from gross spending and flag potential duplicates for review.
- Keep the audit on the Python standard library. Install the agent packages separately in a virtual environment. Store amounts in paise so totals stay exact.
- Use simple category rules and put unfamiliar transactions in `Uncategorized`.
- Return only the requested spending metric. If the model cuts its reply short, show the audit tool result directly.
- Use synthetic transactions for the demo and evaluation. See [data sources](data-sources.md) for the earlier public dataset review.
