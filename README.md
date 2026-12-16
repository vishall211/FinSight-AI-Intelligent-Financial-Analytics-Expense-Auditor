# FinSight AI

FinSight is a project for auditing UPI and bank statement CSVs. The goal is to help users see where their money went, understand monthly spending, and review possible duplicate charges.

**Track:** Agent · **Topic:** UPI and bank statement expense auditor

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

FinSight uses a supplied `category` when present. Otherwise it infers a category from merchant and description text; check inferred categories and `Uncategorized` before relying on category answers. The audit shows credits separately and excludes debits marked as internal transfers from gross spending. A possible duplicate includes line numbers and a reason. Its amount stays in the report until you review the statement.

Common bank headers, separate debit/credit columns, and a clearly named `signed_amount` column are supported. Signed amounts use negative values for debits and positive values for credits. Ambiguous or conflicting rows are rejected with a line-specific error. FinSight does not accept every possible spreadsheet format; rename unusual headers using the [CSV guide](data/README.md). Version 1 accepts INR transaction statements. The first four fields support a basic audit. Reference, time, and account details make duplicate checks more precise when the statement provides them.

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

You can also ask for income, total credits, or spending between two dates. Date ranges include both ends. Income recognizes common labels such as `income`, `salary`, and `payroll`. Refunds and internal transfers are separate, and FinSight points out credits with blank or unfamiliar labels instead of guessing their purpose.

For questions that combine several details, Ollama turns the question into a query with an operation, dates, and filters. The local audit validates the query, reads the selected rows, and calculates the answer in Python. It shows the filters it applied so you can check which transactions counted.

The agent cannot guarantee answers for every possible question or every CSV format. It asks for clarification when dates, categories, or transaction meaning are missing or ambiguous. A transaction statement cannot establish net worth, tax owed, current investment values, affordability, or future spending forecasts; FinSight declines those requests. Past tax and investment transactions can still be queried when they are recorded in the CSV. Category inference is uncertain unless the CSV supplies a category column. Review the results against your statement before relying on them.

You can ask questions like:

- “How much did I pay Book Lane by card in November 2026?”
- “Was my dining bill higher in October or November 2026?”
- “Show my three biggest debits above ₹400 in November 2026.”

The query tool can combine dates, amount cutoffs or inclusive amount ranges, categories, merchants, payment methods, accounts, and transaction kinds. Date range endpoints are inclusive. It supports totals, counts, averages, breakdowns, comparisons, transaction lists, and duplicate checks. Net spending can be compared across periods; it is not broken into groups because refunds must be subtracted. It can ask for clarification when the dates or filters are unclear.

Ranking questions such as “Which month had the highest spending?”, “What was my biggest spending day?”, and “At what time do I spend the most?” are calculated directly from the selected rows. Hourly answers group recorded transaction times into clock hours. Rows with no time are excluded from that comparison and their amounts are shown.

For “when did I spend the most?”, specify a day, month, or time of day. FinSight adds spending across the selected statement and ranks the requested groups. Time of day uses one-hour groups and skips rows with no `transaction_time`. If you ask for the highest spending day and its time, FinSight shows the peak hour on that day.

FinSight reads a temporary copy through the read-only Filesystem MCP server. The agent uses local FastMCP tools for statement queries, spending totals, category breakdowns, and duplicate checks. Closing the agent removes the temporary statement copies.

### Optional Langfuse traces

Copy `.env.example` to `.env` and set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` from your Langfuse project. The agent sends traces only when the bundled sample is active. Questions, model calls, and tool results for that sample can appear in the trace. Audits with a personal CSV stay local. Follow [the trace evidence guide](docs/langfuse-traces/README.md) to capture the assignment evidence.

To publish the curated cases and run their exact-result checks as a Langfuse dataset experiment, configure the same three keys and run:

```sh
.venv/bin/python eval/run_langfuse_eval.py
```

This experiment checks deterministic query calculations after a query plan is supplied. The local Ollama question-planning checks remain separate.

### Demo

**10-minute narrated project demo:** [Watch the video](docs/finsight-demo.mp4). It uses synthetic transactions and verified sample agent outputs. See the [demo outline](docs/demo-script.md) and [rendering script](scripts/render_demo.py) for the walkthrough and source.

## Project progress

The [milestone log](docs/milestones.md) records what shipped and what comes next.

## Assignment evaluation

The [curated evaluation set](eval/dataset.json) contains 12 questions with reviewed query plans and exact expected results for the bundled synthetic statement. Run it from the project folder with:

```sh
.venv/bin/python eval/run_eval.py
```

This checks deterministic calculations and result formatting against the sample. It does not ask Ollama to interpret the questions. The separate [query evaluator](scripts/evaluate_queries.py) checks question planning with Ollama and generated cases. See [the documented failure case](eval/failure_case.md) for an example where a peak-day question was confused with a request to list transactions and how grouped totals fixed it. These finite checks help catch regressions; they cannot prove accuracy for every wording or CSV format.

## License

FinSight is available under the [MIT License](LICENSE).

## Evaluate query coverage

Run the local calculation and import tests with Python’s built-in test runner:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Run the generated query and CSV checks with:

```sh
.venv/bin/python scripts/evaluate_queries.py --rows 500
```

The generated suite checks totals, counts, averages, combined filters, rankings, month wording, requested result counts, high-cardinality labels, varied income/refund/reversal labels, and CSV edge cases against synthetic statements. It exhaustively checks all 384 valid subsets of the supported field filters against metric totals/counts and amount cutoffs/ranges, for 7,296 independent checks on a representative sample. It checks deterministic query and grounding code; it does not prove the language model understands every wording or dataset.

To check calculations against your own imported statement, use:

```sh
.venv/bin/python scripts/evaluate_queries.py --statement /path/to/transactions.csv
```

To also score generated questions against those same rows with the local model, add:

```sh
.venv/bin/python scripts/evaluate_queries.py --statement /path/to/transactions.csv --generated-model-cases --model-case-count 12
```

This check does not add synthetic transactions to your file. It compares core totals and monthly spending with the imported rows, then builds questions from the dates and labels actually present.

To score the saved, labeled query cases against the bundled synthetic data, run:

```sh
.venv/bin/python scripts/evaluate_queries.py --cases data/query_eval_cases.csv
```

The saved set has 44 labeled questions. It includes alternate wording for category rankings, expensive months, low-spending days, incoming and outgoing money, comparisons, missing data, combined rankings with date, category, payment-method, and amount filters, and questions naming multiple values in one filter.

This command uses the local Ollama model. To check whether common questions still work with only the four required CSV columns, run:

```sh
.venv/bin/python scripts/evaluate_queries.py --minimal-model-cases
```

The reusable bank-export example in `tests/fixtures/alternate_bank_export.csv` has separate Debit and Credit columns and alternate headers. To run model checks and end-to-end CLI/MCP checks on it, use:

```sh
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/alternate_bank_export.csv --generated-model-cases --model-case-count 20
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/alternate_bank_export.csv --agent-smoke-cases
```

The signed-amount example uses alternate headers and infers debit or credit from the sign. It has its own live model and app checks:

```sh
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/signed_amount_export.csv --generated-model-cases --model-case-count 120
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/signed_amount_export.csv --agent-smoke-cases
```

The overlapping-label fixture uses `UPI` as both a category and payment method, and `Shop One` as both a merchant and account label. Its end-to-end checks ask which field you mean for ambiguous wording, then verify that explicit category, payment-method, merchant, and account wording returns the matching totals.

```sh
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/overlapping_field_labels.csv --agent-smoke-cases
```

The ranking fixture has a tie for third place. Its smoke check confirms that a “top 3” category request includes both categories tied at the cutoff.

```sh
.venv/bin/python scripts/evaluate_queries.py --statement tests/fixtures/ranking_ties.csv --agent-smoke-cases
```

These generated cases score query plans and deterministic calculations. To smoke-test the complete app, including Filesystem MCP, Ollama, and the audit tool, run one question through the CLI:

```sh
./finsight data/sample_transactions.csv --ask "How much did I spend at Fresh Basket by UPI for Groceries in November 2026?"
```

On the bundled sample, the expected answer is ₹1,600.00. This end-to-end smoke check uses only the synthetic sample statement.

To run the full representative end-to-end set against the sample, use:

```sh
.venv/bin/python scripts/evaluate_queries.py --statement data/sample_transactions.csv --agent-smoke-cases
```

The smoke set checks both answer values and selected tool routes. It uses the local Ollama model for questions that need planning.

To check generated questions against the final CLI/MCP answers as well as the model's query plans, run:

```sh
.venv/bin/python scripts/evaluate_queries.py --generated-agent-cases --agent-case-count 8
```

This selects up to one generated question for each available query operation and compares the returned answer with the transaction rows. It also checks safe replies when fields or requested values are missing. Use `--statement path/to/transactions.csv` to run the same checks against an imported file, and change `--seed` to generate different data and wording.

When a prompt clearly contains separate questions, FinSight answers each part from the selected statement. It preserves comparisons such as September versus October, and explains separately when another part needs information the CSV does not contain.

To run the same checks on your CSV, replace the sample path with your file. Checks for merchant or payment-method filters are skipped when those fields are missing; totals, rankings, counts, duplicates, and unsupported-question handling are still exercised where applicable.

To check the local model, start Ollama and run the labeled cases:

```sh
.venv/bin/python scripts/evaluate_queries.py --cases data/query_eval_cases.csv
```

The labeled cases check expected intent against the production route: common questions may use a deterministic route, while other cases call the local model to build a query plan. To probe different natural phrasings on the generated statement, run:

```sh
.venv/bin/python scripts/evaluate_queries.py --generated-model-cases
```

To sample a different set of question forms, change the seed and use a smaller model batch:

```sh
.venv/bin/python scripts/evaluate_queries.py --rows 100 --seed 901 --generated-model-cases --model-case-count 12
```

Repeat with other seeds to expose planner errors that a single fixed batch may miss.

To check the agent against a statement with only the four required columns, run:

```sh
.venv/bin/python scripts/evaluate_queries.py --minimal-model-cases
```

This writes a temporary minimal CSV and scores category totals, comparisons, monthly breakdowns, net spending, transaction lists, and an unrelated question. It also checks that missing merchant, payment-method, time, category, and income details are disclosed rather than guessed.

This sends generated questions about spending, debits, credits, income, refunds, filters, comparisons, breakdowns, transaction lists, and unsupported requests through the local model. Every generated batch also includes multi-filter ranking questions, including date or month scopes, payment methods, amount thresholds, and requested result counts. It tests a 60-label CSV using a merchant, payment method, and category beyond the first 40 values shown in the model prompt. The generated questions and the hand-labeled cases are regression checks, not proof of perfect answers. A language model cannot be verified against every possible wording or CSV; when it cannot map a question safely to a query, it should ask for clarification.
