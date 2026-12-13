import re
import sys
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

from ..audit import build_report
from ..transactions import read_statement


def create_server(statement: Path) -> FastMCP:
    report = build_report(read_statement(statement))
    server = FastMCP("FinSight audit", log_level="WARNING")

    def select_period(month: str) -> dict:
        if month and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
            raise ValueError("Use YYYY-MM for month or leave it blank for the full statement.")
        return report["months"].get(month, {}) if month else report["totals"]

    @server.tool()
    def monthly_burn(
        month: str = "",
        metric: Literal["gross_spending", "raw_debits", "raw_credits", "all"] = "gross_spending",
    ) -> dict:
        """Get the selected total for a YYYY-MM month or the full statement. Defaults to spending."""
        fields = ("gross_spending", "raw_debits", "raw_credits") if metric == "all" else (metric,)
        period = select_period(month)
        return {
            "currency": report["currency"],
            "month": month or None,
            "period": {field: period[field] for field in fields} if period else None,
            "monthly_breakdown": {
                name: {field: amounts[field] for field in fields}
                for name, amounts in report["months"].items()
            } if not month else None,
            "available_months": list(report["months"]),
        }

    @server.tool()
    def categorize_csv(month: str = "") -> dict:
        """Get exact debit spending by category, merchant, and payment method for a YYYY-MM month or all months."""
        period = select_period(month)
        return {
            "currency": report["currency"],
            "month": month or None,
            "available_months": list(report["months"]),
            "spending": {
                key: period[key] for key in ("by_category", "by_merchant", "by_payment_method")
            } if period else None,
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

    return server


if __name__ == "__main__":
    create_server(Path(sys.argv[1])).run(transport="stdio")
