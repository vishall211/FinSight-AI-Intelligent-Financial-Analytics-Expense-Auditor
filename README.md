# FinSight AI

FinSight is a project for auditing UPI and bank statement CSVs. The goal is to help users see where their money went, understand monthly spending, and review possible duplicate charges.

**Milestone 01** added the synthetic sample, CSV template, and Python audit. **Milestone 02** adds an agent that can answer questions about a selected CSV.

## Prepare a transaction CSV

Download the [upload template](data/transaction_template.csv) and add one row per transaction. The [CSV guide](data/README.md) explains every column, and the [sample statement](data/sample_transactions.csv) shows what a completed file looks like.

## Run an audit

Open the terminal in the project folder and start FinSight:

```sh
./finsight
```

FinSight starts with the sample CSV selected. Enter `1` to show the sample audit, `2` to select and audit your own CSV, or `0` to exit. Press Enter after each choice. In VS Code, use **Terminal → New Terminal** so you can type your choices. The menu shows which CSV is selected and remembers it until you exit.

The sample should show **₹9,597.25 in gross spending** and **one possible duplicate group**.

FinSight looks for Python in `.venv` or `venv`, then falls back to `python3`. Options 1 and 2 work with Python 3.9 or later and use no external packages.

For the full JSON report, pass the CSV path directly with `./finsight data/sample_transactions.csv`. It includes overall and monthly totals, spending by category, merchant and payment method, possible duplicate charges, and refund or reversal details. Amounts are strings with two decimal places so they can be read back without rounding.

FinSight assigns categories using keywords from the merchant name and description. Unknown transactions appear under `Uncategorized`. The audit shows credits separately and excludes debits marked as internal transfers from gross spending. A possible duplicate includes line numbers and a reason. Its amount stays in the report until you review the statement.

If the CSV has an invalid value, the audit shows the line to fix. The first four columns support a basic audit. Reference, time, and account details make duplicate checks more precise when the statement provides them.

## Ask the AI agent

The agent needs Python 3.11 or later, Node.js 24 or later, and [Ollama](https://ollama.com/download). With Ollama running, set up the project from the repository folder:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
ollama pull qwen3:4b
```

Use the command for your installed Python if it has a different name. The model download is about 2.5 GB. Then run `./finsight` and choose `3` to ask about the sample right away. To ask about your own CSV, choose `2` first. To switch back to the sample, choose `1`. The first answer can take a minute or more while Ollama loads the model and runs the tools.

For a quick check, ask **“How much did I spend in November?”** The sample shows **₹3,623.50** and the tool used should be `monthly_burn`. You can run the same question directly:

```sh
./finsight --ask 'How much did I spend in November?'
```

You can also ask for income, total credits, or spending between two dates. Date ranges include both ends. Income counts credits marked `income` in the CSV. Refunds and internal transfers are separate, and FinSight points out credits that were left unclassified.

For questions that combine several details, Ollama turns the question into a query with an operation, dates, and filters. The local audit validates the query, reads the selected rows, and calculates the answer in Python. It shows the filters it applied so you can check which transactions counted.

You can ask questions like:

- “How much did I pay Book Lane by card in November 2026?”
- “Was my dining bill higher in October or November 2026?”
- “Show my three biggest debits above ₹400 in November 2026.”

The query tool can combine dates, amounts, categories, merchants, payment methods, accounts, and transaction kinds. It supports totals, counts, averages, breakdowns, comparisons, transaction lists, and duplicate checks. It can ask for clarification when the dates or filters are unclear.

Ranking questions such as “Which month had the highest spending?”, “What was my biggest spending day?”, and “At what time do I spend the most?” are calculated directly from the selected rows. Hourly answers group recorded transaction times into clock hours. Rows with no time are excluded from that comparison and their amounts are shown.

For “when did I spend the most?”, specify a day, month, or time of day. FinSight adds spending across the selected statement and ranks the requested groups. Time of day uses one-hour groups and skips rows with no `transaction_time`. If you ask for the highest spending day and its time, FinSight shows the peak hour on that day.

FinSight reads a temporary copy through the read-only Filesystem MCP server. The agent uses local FastMCP tools for statement queries, spending totals, category breakdowns, and duplicate checks. Closing the agent removes the temporary statement copies.

### Optional Langfuse traces

Copy `.env.example` to `.env` and set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` from your Langfuse project. The agent sends traces only when the bundled sample is active. Questions, model calls, and tool results for that sample can appear in the trace. Audits with a personal CSV stay local.

## Project progress

The [milestone log](docs/milestones.md) records what shipped and what comes next.

## License

FinSight is available under the [MIT License](LICENSE).
