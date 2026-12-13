import argparse
import asyncio
import json
import shlex
import sys
from pathlib import Path

from .audit import build_report
from .transactions import StatementError, read_statement


SAMPLE_STATEMENT = Path(__file__).resolve().parents[1] / "data" / "sample_transactions.csv"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit a FinSight transaction CSV.")
    parser.add_argument("statement", nargs="?", type=Path, help="Path to the statement CSV.")
    parser.add_argument("--ask", metavar="QUESTION", help="Ask the agent about a CSV or the bundled sample.")
    args = parser.parse_args()
    if args.ask is not None:
        if not args.ask.strip():
            parser.error("--ask requires a question.")
        return run_agent(args.statement or SAMPLE_STATEMENT, args.ask, trace_sample=args.statement is None)
    if args.statement is None:
        try:
            return show_menu()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return 0
    return run_audit(args.statement)


def show_menu() -> int:
    print("Welcome to FinSight AI")
    selection = None
    while True:
        filename = selection[0].name if selection else "None"
        print(f"\nSelected CSV: {filename}")
        print("1. Use the sample statement\n2. Upload or change CSV\n3. Ask the AI agent\n0. Exit")
        choice = input("Choose an option: ").strip()
        if choice in {"1", "2"}:
            new_selection = select_statement(choice)
            if new_selection is not None:
                selection = new_selection
        elif choice == "3":
            if selection is None:
                selection = choose_statement_for_agent()
            if selection is not None:
                statement, is_sample = selection
                run_agent(statement, trace_sample=is_sample)
        elif choice == "0":
            return 0
        else:
            print("Enter 1, 2, 3, or 0.")


def select_statement(choice: str):
    is_sample = choice == "1"
    if is_sample:
        statement = SAMPLE_STATEMENT
    else:
        path = input("Paste or drag your CSV here (Enter to go back): ").strip()
        if not path:
            return None
        statement = statement_path(path)
    if run_audit(statement, summary=True) == 0:
        return statement, is_sample
    return None


def choose_statement_for_agent():
    print("\nChoose a CSV for the agent.")
    while True:
        choice = input("1. Use the sample  2. Upload a CSV  0. Back: ").strip()
        if choice == "0":
            return None
        if choice in {"1", "2"}:
            selection = select_statement(choice)
            if selection is not None:
                return selection
        else:
            print("Enter 1, 2, or 0.")


def statement_path(value: str) -> Path:
    path = Path(value).expanduser()
    if path.exists():
        return path
    try:
        parts = shlex.split(value)
    except ValueError:
        return path
    return Path(parts[0]).expanduser() if len(parts) == 1 else path


def run_agent(statement: Path, question=None, *, trace_sample: bool = False) -> int:
    if sys.version_info < (3, 11):
        print("The agent needs Python 3.11 or later. See the README for setup.", file=sys.stderr)
        return 1
    try:
        from .agent.graph import AgentError, ask_statement
    except ImportError:
        print("Install the agent dependencies from requirements.txt first. See the README.", file=sys.stderr)
        return 1

    try:
        return asyncio.run(ask_statement(statement, question, trace_sample=trace_sample))
    except UnicodeDecodeError:
        print("Could not read the statement. Save it as a UTF-8 CSV.", file=sys.stderr)
        return 1
    except (AgentError, ValueError, OSError) as error:
        print(f"Could not run the agent. {error}", file=sys.stderr)
        return 1
    except ExceptionGroup as error:
        print(f"Could not connect to MCP. {error.exceptions[0]}", file=sys.stderr)
        return 1


def run_audit(statement: Path, *, summary: bool = False) -> int:
    try:
        transactions = read_statement(statement)
    except UnicodeDecodeError:
        print("Could not read the statement. Save it as a UTF-8 CSV.", file=sys.stderr)
        return 1
    except (StatementError, OSError) as error:
        print(f"Could not read the statement. {error}", file=sys.stderr)
        return 1

    report = build_report(transactions)
    if summary:
        print_summary(report)
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def print_summary(report: dict) -> None:
    totals = report["totals"]
    print(f"\nAudit summary · {report['transaction_count']} transactions")
    print(f"Gross spending: ₹{totals['gross_spending']}")
    print(f"Total credits:  ₹{totals['raw_credits']}")
    print("\nMonthly spending")
    for month, amounts in report["months"].items():
        print(f"  {month}: ₹{amounts['gross_spending']}")

    if totals["by_category"]:
        print("\nSpending by category")
        for category, amount in totals["by_category"].items():
            print(f"  {category}: ₹{amount}")

    duplicates = report["duplicate_candidates"]
    print(f"\nPossible duplicate groups: {len(duplicates)}")
    for duplicate in duplicates:
        lines = ", ".join(str(line) for line in duplicate["lines"])
        print(f"  Lines {lines} · ₹{duplicate['amount']} · {duplicate['reason']}")

    if report["refunds_and_reversals"]:
        print("\nRefunds and reversals")
        for adjustment in report["refunds_and_reversals"]:
            original = adjustment["original_line"]
            link = f"Original purchase on line {original}." if original else "No purchase linked."
            print(f"  Line {adjustment['line']} · {adjustment['kind'].title()} · ₹{adjustment['amount']} · {link}")


if __name__ == "__main__":
    raise SystemExit(main())
