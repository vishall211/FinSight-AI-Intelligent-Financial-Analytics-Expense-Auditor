# FinSight AI

FinSight reads bank and UPI transaction CSV files. It totals spending, highlights possible duplicate charges, and answers questions about the transactions in the file.

## Project details

- **Track:** Agent
- **Project:** UPI and bank statement expense auditor
- **Agent flow:** LangGraph ReAct tool loop
- **Local model:** Qwen3 4B through Ollama
- **Model context:** 8,192 tokens
- **Agent tools:** Three narrowly focused tools

## What you need

- Python 3.11 or newer
- Node.js 24 or newer
- [Ollama](https://ollama.com/download)

## Install and run

### macOS

Open Terminal in the project folder and run these setup commands once:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
ollama pull qwen3:4b
```

Start the menu:

```sh
./finsight
```

You can also double-click `finsight` in Finder. If macOS asks which app to use, choose **Terminal**. Keep Ollama running when you use the AI agent.

### Windows

Open PowerShell in the project folder and run these setup commands once:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
ollama pull qwen3:4b
```

Start the menu:

```powershell
.\.venv\Scripts\python.exe -m src.app
```

Keep Ollama running when you use the AI agent.

### Open the interactive dashboard

The dashboard opens in **Light** mode by default. Its visible **System / Light / Dark** control lets you choose another appearance. System follows your computer's appearance setting; Light and Dark use FinSight's own palettes. The dashboard also includes CSV upload, spending charts, transaction search, duplicate and refund review, and agent chat for the selected statement.

On macOS, run:

```sh
.venv/bin/python -m streamlit run src/dashboard.py
```

On Windows, run:

```powershell
.\.venv\Scripts\python.exe -m streamlit run src/dashboard.py
```

Streamlit opens the dashboard in your browser. Ollama must be available when you ask the agent a question.

### Run a specific CSV or ask a question

On macOS:

```sh
./finsight "path/to/transactions.csv"
./finsight --ask 'How much did I spend in November?'
```

On Windows, replace the example path and question as needed:

```powershell
.\.venv\Scripts\python.exe -m src.app "path\to\transactions.csv"
.\.venv\Scripts\python.exe -m src.app --ask "How much did I spend in November?"
```

After pulling updates that change `requirements.txt`, refresh the Python environment.

On macOS:

```sh
.venv/bin/python -m pip install -r requirements.txt
```

On Windows:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The menu lets you:

- Choose the sample statement.
- Select a CSV from your computer.
- Ask questions about the selected statement.
- Open the dashboard with option **4**. It starts with the selected CSV, and you can replace it from the dashboard.
- Exit the program.

The sample audit should show **₹9,597.25 gross spending** and **one possible duplicate group**.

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
- Pandas calculates monthly totals and category, merchant, and payment-method summaries. It also filters rows before FinSight checks for possible duplicates.
- A separate structured query path handles detailed filters and rankings, with Python validating the query against the statement.
- A temporary copy of the CSV is made available through the read-only Filesystem MCP server.

The local FastMCP server registers the three agent tools plus `query_statement`. The ReAct agent receives only the three required tools; the separate query path uses `query_statement` for questions that need more detailed filters.

If the data is missing or the question is unclear, FinSight can say so or ask for more detail. A transaction CSV cannot show facts it does not contain, such as your current bank balance, net worth, tax owed, or future spending.

## Tracing and evaluation

Langfuse tracing is optional. It is enabled only for the bundled synthetic statement. To use it, copy `.env.example` to `.env` and add your Langfuse project settings. Keep `.env` private; Git ignores it.

The reviewed calculation evaluation has 12 cases and passed **12/12**. The refreshed Langfuse dataset experiment recorded **1.00** for exact-result match and field accuracy. A separate run checked all **44 saved natural-language questions** with Qwen3 4B; **44/44 passed**. These checks cover the saved sample cases, not every possible question or CSV format. See the [model-check summary](Evaluation/model-check-summary.json) for that run.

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

- [Watch the project demo on Google Drive](https://drive.google.com/file/d/10JBXLfFhqTkj-9SqMtRgKIxuoarTSRRw/view?usp=sharing) or [read the demo notes](Demonstration/walkthrough.md).
- [Read the milestone overview](Milestones/README.md).

The 253 MB recording is stored with Git LFS. Install Git LFS before cloning if you want the video file; the app itself does not need Git LFS.

## License

FinSight is available under the [MIT License](LICENSE).
