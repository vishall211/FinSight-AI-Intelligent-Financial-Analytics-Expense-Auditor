# FinSight AI

FinSight is a project for auditing UPI and bank statement CSVs. The goal is to help users see where their money went, understand monthly spending, and review possible duplicate charges.

**Milestone 01** ships a synthetic sample, a CSV template, and a Python audit you can run from the terminal.

## Prepare a transaction CSV

Download the [upload template](data/transaction_template.csv) and add one row per transaction. The [CSV guide](data/README.md) explains every column, and the [sample statement](data/sample_transactions.csv) shows what a completed file looks like.

## Run an audit

Open the terminal in the project folder and start FinSight:

```sh
./finsight
```

Enter `1` to audit the sample, `2` to paste or drag in your CSV, or `0` to exit. Press Enter after each choice. In VS Code, use **Terminal → New Terminal** so you can type your choices. The menu shows a readable summary and lets you run another audit.

The sample should show **₹9,597.25 in gross spending** and **one possible duplicate group**.

FinSight uses your local `venv` when it exists and otherwise uses `python3`. Python 3.9 or later works. The audit currently uses the standard library, so there are no external packages to install. To set up a virtual environment:

```sh
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

For the full JSON report, pass the CSV path directly with `./finsight data/sample_transactions.csv`. It includes overall and monthly totals, spending by category, merchant and payment method, possible duplicate charges, and refund or reversal details. Amounts are strings with two decimal places so they can be read back without rounding.

FinSight assigns categories using keywords from the merchant name and description. Unknown transactions appear under `Uncategorized`. The audit shows credits separately and excludes debits marked as internal transfers from gross spending. A possible duplicate includes line numbers and a reason. Its amount stays in the report until you review the statement.

If the CSV has an invalid value, the audit shows the line to fix. The first four columns support a basic audit. Reference, time, and account details make duplicate checks more precise when the statement provides them.

## Project progress

The [milestone log](docs/milestones.md) records what shipped and what comes next.

## License

FinSight is available under the [MIT License](LICENSE).
