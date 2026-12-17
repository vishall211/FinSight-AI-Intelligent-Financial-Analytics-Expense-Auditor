import re
import sys
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
from mcp.server.fastmcp import FastMCP

from ..audit import (
    build_report,
    duplicate_candidates,
    inferred_category_note,
    format_amount,
    is_income_kind,
    KNOWN_CREDIT_KINDS,
    spending_category,
    uncategorized_spending_note,
)
from ..transactions import read_statement
from .query_engine import StatementQuery, query_statement_rows


def create_server(statement: Path) -> FastMCP:
    transactions = read_statement(statement)
    report = build_report(transactions)
    frame = pd.DataFrame([{
        "line": row.line,
        "date": row.date,
        "month": row.date.strftime("%Y-%m"),
        "amount_paise": row.amount_paise,
        "direction": row.direction,
        "kind": row.kind,
        "category": spending_category(row),
        "merchant": row.merchant or "Unspecified",
        "payment_method": row.payment_method or "unspecified",
    } for row in transactions])
    server = FastMCP("FinSight audit", log_level="WARNING")

    def summarize_frame(selected: pd.DataFrame) -> dict:
        debit = selected[selected["direction"] == "debit"]
        credit = selected[selected["direction"] == "credit"]
        spending = debit[debit["kind"] != "internal_transfer"]
        income = credit.loc[credit["kind"].map(is_income_kind).astype(bool)]
        unclassified = credit[~credit["kind"].isin(KNOWN_CREDIT_KINDS)]
        return {
            "raw_debits": format_amount(int(debit["amount_paise"].sum())),
            "raw_credits": format_amount(int(credit["amount_paise"].sum())),
            "gross_spending": format_amount(int(spending["amount_paise"].sum())),
            "income": format_amount(int(income["amount_paise"].sum())),
            "unclassified_credits": format_amount(int(unclassified["amount_paise"].sum())),
            "by_category": group_totals(spending, "category"),
            "by_merchant": group_totals(spending, "merchant"),
            "by_payment_method": group_totals(spending, "payment_method"),
        }

    def group_totals(selected: pd.DataFrame, column: str) -> dict:
        totals = selected.groupby(column, sort=True)["amount_paise"].sum()
        return {
            str(name): format_amount(int(amount))
            for name, amount in totals.items()
        }

    def select_period(month: str) -> dict:
        if month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("Use YYYY-MM for month or leave it blank for the full statement.")
        selected = frame if not month else frame[frame["month"] == month]
        return summarize_frame(selected) if not selected.empty else {}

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
            selected = frame[frame["date"].between(start, end, inclusive="both")]
            period = summarize_frame(selected) if not selected.empty else {}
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
                name: {field: summarize_frame(group)[field] for field in fields}
                for name, group in frame.groupby("month", sort=True)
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
        selected_frame = frame if not month else frame[frame["month"] == month]
        grouped = summarize_frame(selected_frame)
        return {
            "currency": report["currency"],
            "month": month or None,
            "available_months": list(report["months"]),
            "spending": {
                key: grouped[key] for key in ("by_category", "by_merchant", "by_payment_method")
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
        selected_lines = set(frame.loc[frame["month"] == month, "line"]) if month else None
        selected_transactions = [
            row for row in transactions
            if selected_lines is None or row.line in selected_lines
        ]
        groups = duplicate_candidates(selected_transactions)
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
