import operator
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..audit import duplicate_candidates, normalized_label, spending_category
from ..transactions import Transaction


class AmountFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator: Literal["gt", "gte", "lt", "lte", "eq"]
    rupees: Decimal = Field(ge=0, max_digits=18, decimal_places=2)


class StatementScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    start_date: date | None = None
    end_date: date | None = None
    category: str | None = None
    merchant: str | None = None
    payment_method: Literal["upi", "card", "bank_transfer", "autopay", "cash", "cheque", "other"] | None = None
    account: str | None = None
    transaction_kind: Literal["purchase", "income", "refund", "reversal", "internal_transfer", "fee", "other"] | None = None
    description: str | None = None
    reference: str | None = None
    amount: AmountFilter | None = None

    @field_validator("category", "merchant", "account", "description", "reference", mode="before")
    @classmethod
    def optional_filter(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value.casefold() in {"", "all", "any", "none", "n/a"}:
                return None
        return value

    @model_validator(mode="after")
    def check_period(self):
        if self.month and (self.start_date or self.end_date):
            raise ValueError("Use a month or a date range.")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Start date must be on or before end date.")
        return self


class StatementQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["total", "count", "average", "breakdown", "compare", "list", "largest", "duplicates",
                       "clarify", "unsupported"]
    metric: Literal["spending", "income", "credits", "debits", "transactions"] = "spending"
    scope: StatementScope = Field(default_factory=StatementScope)
    comparison: StatementScope | None = None
    group_by: Literal["category", "merchant", "payment_method", "account", "transaction_kind",
                      "month", "date", "weekday", "hour", "date_hour"] = "category"
    limit: int = Field(default=5, ge=1, le=20)
    clarification: str = ""

    @model_validator(mode="after")
    def check_operation(self):
        if self.operation == "compare" and (not self.comparison or not self.comparison.model_fields_set):
            raise ValueError("Choose two periods or groups to compare.")
        if self.metric == "transactions" and self.operation in {"total", "average", "compare", "breakdown"}:
            raise ValueError("Choose a money metric to calculate amounts, or count/list transactions.")
        return self


METRIC_LABELS = {
    "spending": "Gross spending",
    "income": "Recorded income",
    "credits": "Total credits",
    "debits": "Total debits",
    "transactions": "Transactions",
}
AMOUNT_OPERATORS = {
    "gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le, "eq": operator.eq,
}


def rupees(paise: int | Decimal) -> str:
    return f"₹{Decimal(paise) / 100:,.2f}"


def display_text(value: str) -> str:
    return "".join(character if character.isprintable() else " " for character in value)


def matches_metric(transaction: Transaction, metric: str) -> bool:
    if metric == "transactions":
        return True
    if metric == "income":
        return transaction.direction == "credit" and transaction.kind == "income"
    if metric == "credits":
        return transaction.direction == "credit"
    return transaction.direction == "debit" and (metric == "debits" or transaction.kind != "internal_transfer")


def row_labels(transaction: Transaction) -> dict[str, str]:
    day = transaction.date.isoformat()
    return {
        "category": spending_category(transaction),
        "merchant": transaction.merchant,
        "payment_method": transaction.payment_method,
        "account": transaction.account_label,
        "transaction_kind": transaction.kind,
        "description": transaction.description,
        "reference": transaction.reference,
        "month": day[:7],
        "date": day,
        "weekday": transaction.date.strftime("%A"),
    }


def selected_rows(transactions: list[Transaction], metric: str, scope: StatementScope) -> list[Transaction]:
    values = scope.model_dump(exclude_none=True, exclude={"start_date", "end_date", "amount"})
    filters = {name: normalized_label(value) for name, value in values.items()}
    rows = []
    for transaction in transactions:
        if not matches_metric(transaction, metric):
            continue
        if scope.start_date and transaction.date < scope.start_date:
            continue
        if scope.end_date and transaction.date > scope.end_date:
            continue
        if scope.amount and not AMOUNT_OPERATORS[scope.amount.operator](
            transaction.amount_paise, scope.amount.rupees * 100
        ):
            continue
        labels = row_labels(transaction)
        if not labels["merchant"]:
            labels["merchant"] = transaction.description
        if any(
            needle not in normalized_label(labels[field]) if field in {"merchant", "description"}
            else needle != normalized_label(labels[field])
            for field, needle in filters.items()
        ):
            continue
        rows.append(transaction)
    return rows


def scope_label(scope: StatementScope) -> str:
    values = scope.model_dump(mode="json", exclude_none=True, exclude={"amount"})
    parts = [f"{name.replace('_', ' ')}: {display_text(value)}" for name, value in values.items()]
    if scope.amount:
        symbols = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "eq": "="}
        parts.append(f"amount {symbols[scope.amount.operator]} ₹{scope.amount.rupees:,.2f}")
    return ", ".join(parts) or "whole statement"


def ranked_groups(totals: Counter, limit: int) -> list[tuple[str, int]]:
    if not totals:
        return []
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    cutoff = ordered[min(limit, len(ordered)) - 1][1]
    return [(name, amount) for name, amount in ordered if amount >= cutoff]


def hourly_totals(rows: list[Transaction]) -> tuple[Counter, list[Transaction]]:
    totals = Counter()
    missing = []
    for row in rows:
        if row.transaction_time:
            hour = row.transaction_time[:2]
            totals[f"{hour}:00–{hour}:59"] += row.amount_paise
        else:
            missing.append(row)
    return totals, missing


def missing_times_note(rows: list[Transaction]) -> str:
    amount = sum(row.amount_paise for row in rows)
    transactions = "transaction" if len(rows) == 1 else "transactions"
    return f"Time comparison excluded {len(rows)} untimed {transactions} totaling {rupees(amount)}."


def spending_breakdown(rows: list[Transaction], query: StatementQuery, label: str, scope: str) -> dict:
    group = query.group_by
    missing = []
    if group == "hour":
        totals, missing = hourly_totals(rows)
        if not totals:
            return {"answer": "The matching transactions have no recorded times. "
                              "Add transaction_time to the CSV to compare spending by hour."}
    else:
        totals = Counter()
        for row in rows:
            key = row.date.isoformat() if group == "date_hour" else row_labels(row)[group]
            totals[key or "Unspecified"] += row.amount_paise

    group_name = {"date_hour": "date", "hour": "hour of day"}.get(group, group.replace("_", " "))
    lines = [f"{label} by {group_name} ({scope}):"]
    ranked = ranked_groups(totals, query.limit)
    for name, amount in ranked:
        lines.append(f"- {display_text(name)}: {rupees(amount)}")
        if group != "date_hour":
            continue
        day_rows = [row for row in rows if row.date.isoformat() == name]
        hours, untimed = hourly_totals(day_rows)
        if not hours:
            lines.append("  No transaction times were recorded on this date.")
        for hour, hourly_amount in ranked_groups(hours, 1):
            times = sorted({row.transaction_time[:5] for row in day_rows if row.transaction_time[:2] == hour[:2]})
            recorded = f" Recorded at {times[0]}." if len(times) == 1 else ""
            lines.append(f"  Peak hour: {hour}, {rupees(hourly_amount)}.{recorded}")
        if untimed and hours:
            lines.append(f"  {missing_times_note(untimed)}")
    if missing:
        lines.append(missing_times_note(missing))
    return {
        "answer": "\n".join(lines),
        "groups": [{"label": name, "amount_paise": amount} for name, amount in ranked],
    }


def query_statement_rows(transactions: list[Transaction], query: StatementQuery) -> dict:
    operation = query.operation
    if operation == "clarify":
        return {"answer": query.clarification or "Which transactions or period did you mean?"}
    if operation == "unsupported":
        return {"answer": "I can answer questions about the selected CSV, such as totals, comparisons, "
                          "breakdowns, or matching transactions."}

    metric = "spending" if operation == "duplicates" else query.metric
    rows = selected_rows(transactions, metric, query.scope)
    total = sum(transaction.amount_paise for transaction in rows)
    scope = scope_label(query.scope)
    label = METRIC_LABELS[metric]

    if operation == "compare":
        overrides = query.comparison.model_dump(exclude_unset=True)
        first = query.scope.model_dump()
        if {"month", "start_date", "end_date"} & overrides.keys():
            first.update(month=None, start_date=None, end_date=None)
        other_scope = StatementScope.model_validate({**first, **overrides})
        other = selected_rows(transactions, metric, other_scope)
        other_total = sum(transaction.amount_paise for transaction in other)
        comparison = scope_label(other_scope)
        if not rows or not other:
            missing = scope if not rows else comparison
            return {"answer": f"No matching transactions for {missing}. I couldn’t compare the two selections."}
        difference = abs(total - other_total)
        higher = scope if total > other_total else comparison
        change = f"The total was {rupees(difference)} higher for {higher}." if difference else "The totals were equal."
        return {
            "answer": f"{label}: {rupees(total)} for {scope} vs {rupees(other_total)} for {comparison}. "
                      f"{change}",
            "amount_paise": total, "comparison_amount_paise": other_total,
        }
    if operation == "count":
        return {"answer": f"{len(rows)} matching transactions ({scope}, {label.lower()}).", "count": len(rows)}
    if not rows:
        return {"answer": f"No matching transactions for {scope} ({label.lower()}).", "count": 0}
    if operation in {"total", "average"}:
        amount = Decimal(total) / len(rows) if operation == "average" else total
        label = f"Average {label.lower()} per transaction" if operation == "average" else label
        return {"answer": f"{label} ({scope}): {rupees(amount)}.", "count": len(rows), "total_paise": total}
    if operation == "breakdown":
        return spending_breakdown(rows, query, label, scope)
    if operation == "duplicates":
        groups = duplicate_candidates(rows)
        heading = f"{len(groups)} possible duplicate groups ({scope})."
        lines = [
            f"- {group['date']}: ₹{Decimal(group['amount']):,.2f}, lines {', '.join(map(str, group['lines']))}"
            for group in groups[:query.limit]
        ]
    else:
        if operation == "largest":
            rows.sort(key=lambda transaction: transaction.amount_paise, reverse=True)
        else:
            rows.sort(key=lambda transaction: transaction.date, reverse=True)
        heading = f"Showing {min(len(rows), query.limit)} of {len(rows)} matching transactions ({scope}):"
        lines = [
            f"- {row.date}: {display_text(row.description)} · {rupees(row.amount_paise)} {row.direction} (line {row.line})"
            for row in rows[:query.limit]
        ]
    return {"answer": "\n".join([heading, *lines])}
