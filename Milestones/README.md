# FinSight milestones

FinSight is built in milestones. Each one adds a part of the project:

1. **Milestone 01:** read a transaction CSV and prepare an audit.
2. **Milestone 02:** answer questions about the selected CSV.
3. **Milestone 03:** check the results and show how the project works.
4. **Milestone 04:** give the user an interactive dashboard for the audit and agent.

The milestones build on each other. The agent depends on the CSV reader and audit from Milestone 01. The dashboard reuses those calculations and the agent, while Milestone 03 records evaluation and demo evidence.

## Milestone 01 · Read and audit a CSV

**Goal:** help a user review a bank or UPI statement without calculating every total by hand.

FinSight checks transaction dates, amounts, and whether money went out or came in. It then reports:

- Total spending and credits.
- Spending by month and category.
- Possible duplicate charges.
- Refunds that can be linked to an earlier purchase.

The project includes a sample statement and a template. The sample has 22 synthetic transactions. Its audit shows **₹9,597.25 gross spending** and **one possible duplicate group**.

This milestone gives the rest of the project a checked set of transaction rows to work with.

- [Milestone 01 details](01-csv-audit.md)
- [CSV guide and column descriptions](../Dataset/README.md)

## Milestone 02 · Ask questions about a statement

**Goal:** let a user ask questions in plain language and get answers calculated from the selected CSV.

Ollama runs Qwen3 4B locally and helps interpret the question. LangGraph coordinates the steps. A small group of local FastMCP tools provides the calculations. The selected CSV is copied to a temporary location and read through the read-only Filesystem MCP server.

Python checks the query and calculates the result from matching rows. If the statement is missing a needed detail, or the question could mean more than one thing, FinSight can explain the gap or ask the user to clarify.

For the sample statement:

- “How much did I spend in November?” returns **₹3,623.50**.
- A question filtered by month, merchant, payment method, and category returned **₹1,600.00**. The answer also disclosed that the category came from the description, not an explicit CSV label.

- [Milestone 02 details](02-financial-agent.md)

## Milestone 03 · Check and demonstrate the project

**Goal:** check known results, record evidence, and give reviewers a clear walkthrough.

The project includes 12 reviewed questions with expected query plans and results. The local calculation evaluation passed **12/12** cases. A Langfuse dataset experiment recorded **1.00** for exact-result match and field accuracy on those supplied plans.

These scores have a specific limit: they check the calculations after the query plan is supplied. They do not prove that the model will understand every possible question or CSV layout. The project also keeps separate model-planning checks and a written [failure case](../Evaluation/failure_case.md) describing a peak-day mistake and its fix.

The saved Langfuse traces use only the synthetic sample. The [project demo on Google Drive](https://drive.google.com/file/d/10JBXLfFhqTkj-9SqMtRgKIxuoarTSRRw/view?usp=sharing) shows the audit, sample questions, trace, evaluation, and known limits. See the [walkthrough notes](../Demonstration/walkthrough.md) for details.

- [Milestone 03 details](03-evaluation-and-demo.md)
- [Evaluation files](../Evaluation/)
- [Trace evidence](../Documentation/Tracing/README.md)
- [Demo outline](../Demonstration/walkthrough.md)

## Milestone 04 · Interactive dashboard

The browser dashboard brings CSV upload, spending charts, transaction search, review flags, and agent chat together in one place. It uses the existing audit and agent logic.

- [Milestone 04 details and run commands](04-dashboard.md)

## Run the project checks

Follow the main [README](../README.md) to install and start FinSight. To repeat the 12 local calculation cases, run this from the project folder:

```sh
.venv/bin/python Evaluation/run_local_eval.py
```

The run should finish with `12/12 cases passed`. The [developer guide](../Documentation/developer-guide.md) lists other checks and explains what they cover.
