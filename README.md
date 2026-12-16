# FinSight AI

FinSight reads bank and UPI transaction CSV files. It totals spending, highlights possible duplicate charges, and answers questions about the transactions in the file.

## Project details

- **Track:** Agent
- **Project:** UPI and bank statement expense auditor
- **Agent flow:** LangGraph with ReAct-style tool use
- **Local model:** Qwen3 4B through Ollama
- **Model context:** 8,192 tokens
- **Audit tools:** Four local tools

## What you need

- Python 3.11 or newer
- Node.js 24 or newer
- [Ollama](https://ollama.com/download)

## Install and run

### First-time setup on macOS

Open Terminal in the project folder and run these commands once:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci
ollama pull qwen3:4b
```

Keep Ollama running when you want to use the AI agent. After setup, you can start FinSight by double-clicking the `finsight` file in Finder. If macOS asks what to use to open it, choose **Terminal**. The menu opens in Terminal.

You can also start it from Terminal with `./finsight`.

### Windows

First-time setup:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
ollama pull qwen3:4b
```

Then start FinSight from PowerShell:

```powershell
.\.venv\Scripts\python.exe -m src.app
```

The menu lets you:

- Choose the sample statement.
- Select a CSV from your computer.
- Ask questions about the selected statement.
- Exit the program.

The sample audit should show **₹9,597.25 gross spending** and **one possible duplicate group**.

To ask a question directly, use:

```sh
./finsight --ask 'How much did I spend in November?'
```

On Windows:

```powershell
.\.venv\Scripts\python.exe -m src.app --ask "How much did I spend in November?"
```

For the sample statement, the answer is **₹3,623.50**. FinSight also shows which tool it used.

## CSV files

Start with the [CSV template](Dataset/transaction_template.csv). The [CSV guide](Dataset/README.md) explains each column and the supported formats.

The four basic columns are:

- `date`
- `description`
- `amount`
- `type`

Other useful columns can be included when the statement has them. FinSight supports some common Indian bank export formats, but it does not support every kind of financial spreadsheet. Category guesses based on descriptions can be wrong, so check them before relying on a category comparison.

## How answers work

- Ollama helps understand the question.
- FinSight checks the query and finds the matching CSV rows.
- Python calculates the answer from those rows.
- A temporary copy of the CSV is made available through the read-only Filesystem MCP server.
- Four local FastMCP tools handle monthly totals, category summaries, duplicate checks, and general statement queries.

If the data is missing or the question is unclear, FinSight can say so or ask for more detail. A transaction CSV cannot show facts it does not contain, such as your current bank balance, net worth, tax owed, or future spending.

## Tracing and evaluation

Langfuse tracing is optional. It is enabled only for the bundled synthetic statement. To use it, copy `.env.example` to `.env` and add your Langfuse project settings. Keep `.env` private; Git ignores it.

The reviewed evaluation has 12 cases. The local calculation check passed **12/12**. The Langfuse dataset experiment recorded **1.00** for exact-result match and field accuracy. These checks verify calculations when a query plan is already provided. They do not prove that the model understands every question or every CSV format.

- [Developer guide](Documentation/developer-guide.md): commands for project checks.
- [Trace evidence](Documentation/Tracing/README.md): saved sample records and setup notes.

To repeat the local calculation check, run:

```sh
.venv/bin/python Evaluation/run_local_eval.py
```

To run the broader deterministic checks on generated transactions, run:

```sh
.venv/bin/python Evaluation/run_query_checks.py --rows 500
```

To check saved questions with the local Ollama model, run:

```sh
.venv/bin/python Evaluation/run_query_checks.py --cases Evaluation/labeled_questions.csv
```

Model-based checks can take several minutes. They test a limited set of questions and data; they cannot guarantee correct answers to every question or every dataset. The developer guide lists the available checks and what each one covers.

## Demo and milestones

- [Watch the narrated demo](Demonstration/finsight-demo.mp4). It uses synthetic transactions and computer-generated narration.
- [Read the demo outline](Demonstration/walkthrough.md).
- [Read the milestone overview](Milestones/README.md).

## License

FinSight is available under the [MIT License](LICENSE).
