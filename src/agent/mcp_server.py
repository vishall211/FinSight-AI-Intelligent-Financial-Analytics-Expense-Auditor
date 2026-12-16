import re
import sys
from datetime import date
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from ..audit import (
    build_report,
    inferred_category_note,
    summarize,
    uncategorized_spending_note,
)
from ..transactions import read_statement
from .statement_query import StatementQuery, query_statement_rows


def create_server(statement: Path) -> FastMCP:
    transactions = read_statement(statement)
    report = build_report(transactions)
    server = FastMCP("FinSight audit", log_level="WARNING")

    def select_period(month: str) -> dict:
        if month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("Use YYYY-MM for month or leave it blank for the full statement.")
        return report["months"].get(month, {}) if month else report["totals"]

    @server.tool()
    def monthly_burn(
        month: str = "",
        metric: Literal["gross_spending", "income", "raw_debits", "raw_credits", "all"] = "gross_spending",
        start_date: str = "",
        end_date: str = "",
    ) -> dict:
        """Get spending, income, or credits for a month, an inclusive YYYY-MM-DD range, or the full statement."""
        if start_date or end_date:
            if month or not start_date or not end_date:
                raise ValueError("Provide a month or both dates for a range.")
            start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
            if start > end:
                raise ValueError("The start date must be on or before the end date.")
            matching = [transaction for transaction in transactions if start <= transaction.date <= end]
            period = summarize(matching) if matching else {}
        else:
            period = select_period(month)
        fields = {
            "all": ("gross_spending", "raw_debits", "raw_credits"),
            "income": ("income", "unclassified_credits"),
        }.get(metric, (metric,))
        return {
            "currency": report["currency"],
            "month": month or None,
            "start_date": start_date or None,
            "end_date": end_date or None,
            "period": {field: period[field] for field in fields} if period else None,
            "monthly_breakdown": {
                name: {field: amounts[field] for field in fields}
                for name, amounts in report["months"].items()
            } if not (month or start_date) else None,
            "available_months": list(report["months"]),
        }

    @server.tool()
    def categorize_csv(month: str = "") -> dict:
        """Get exact debit spending by category, merchant, and payment method for a YYYY-MM month or all months."""
        period = select_period(month)
        selected_transactions = [
            row for row in transactions
            if not month or row.date.strftime("%Y-%m") == month
        ]
        return {
            "currency": report["currency"],
            "month": month or None,
            "available_months": list(report["months"]),
            "spending": {
                key: period[key] for key in ("by_category", "by_merchant", "by_payment_method")
            } if period else None,
            "category_notes": [
                note for note in (
                    inferred_category_note(selected_transactions),
                    uncategorized_spending_note(selected_transactions),
                ) if note
            ],
        }

    @server.tool()
    def find_duplicates(month: str = "") -> dict:
        """Find possible duplicate debit charges, with line numbers and reasons, for a YYYY-MM month or all months."""
        select_period(month)
        groups = [
            group for group in report["duplicate_candidates"]
            if not month or group["date"].startswith(month)
        ]
        return {
            "currency": report["currency"],
            "month": month or None,
            "available_months": list(report["months"]),
            "count": len(groups),
            "groups": groups,
        }

    @server.tool()
    def query_statement(query: StatementQuery) -> dict:
        """Calculate a validated query using the selected statement."""
        return query_statement_rows(transactions, query)

    return server


if __name__ == "__main__":
    create_server(Path(sys.argv[1])).run(transport="stdio")
