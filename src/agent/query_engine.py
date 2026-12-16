import operator
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..audit import (
    KNOWN_CREDIT_KINDS,
    duplicate_candidates,
    inferred_category_note,
    is_income_kind,
    normalized_label,
    spending_category,
    uncategorized_spending_note,
)
from ..transactions import Transaction


class AmountFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operator: Literal["gt", "gte", "lt", "lte", "eq"]
    rupees: Decimal = Field(ge=0, max_digits=18, decimal_places=2)


class AmountRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minimum_rupees: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    maximum_rupees: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)

    @model_validator(mode="after")
    def check_range(self):
        if self.minimum_rupees is None and self.maximum_rupees is None:
            raise ValueError("An amount range needs at least one boundary.")
        if (
            self.minimum_rupees is not None and self.maximum_rupees is not None
            and self.minimum_rupees > self.maximum_rupees
        ):
            raise ValueError("The minimum amount must not exceed the maximum amount.")
        return self


class StatementScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    start_date: date | None = None
    end_date: date | None = None
    category: str | None = None
    merchant: str | None = None
    payment_method: str | None = None
    account: str | None = None
    transaction_kind: str | None = None
    description: str | None = None
    reference: str | None = None
    amount: AmountFilter | None = None
    amount_range: AmountRange | None = None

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
        if self.amount and self.amount_range:
            raise ValueError("Use one amount cutoff or one amount range.")
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Start date must be on or before end date.")
        return self


class StatementQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["total", "count", "average", "breakdown", "compare", "list", "largest", "duplicates",
                       "clarify", "unsupported"]
    metric: Literal["spending", "income", "credits", "debits", "refunds", "net_spending", "transactions"] = "spending"
    scope: StatementScope = Field(default_factory=StatementScope)
    comparison: StatementScope | None = None
    group_by: Literal["category", "merchant", "payment_method", "account", "transaction_kind",
                      "month", "week", "date", "weekday", "hour", "date_hour"] = "category"
    rank_direction: Literal["highest", "lowest", "none"] = "highest"
    limit: int = Field(default=5, ge=1, le=20)
    include_all_groups: bool = False
    clarification: str = ""

    @model_validator(mode="after")
    def check_operation(self):
        if self.operation == "compare" and (not self.comparison or not self.comparison.model_fields_set):
            raise ValueError("Choose two periods or groups to compare.")
        allowed_metrics = OPERATION_METRICS.get(self.operation)
        if allowed_metrics and self.metric not in allowed_metrics:
            raise ValueError(f"Metric '{self.metric}' is not supported for {self.operation}.")
        if self.rank_direction == "lowest" and self.operation != "breakdown":
            raise ValueError("Choose a grouped breakdown for lowest or highest rankings.")
        return self


METRIC_LABELS = {
    "spending": "Gross spending",
    "income": "Recorded income",
    "credits": "Total credits",
    "debits": "Total debits",
    "refunds": "Total refunds",
    "net_spending": "Net spending after refunds",
    "transactions": "Transactions",
}
OPERATION_METRICS = {
    "total": {"spending", "income", "credits", "debits", "refunds", "net_spending"},
    "count": {"spending", "income", "credits", "debits", "refunds", "net_spending", "transactions"},
    "average": {"spending", "income", "credits", "debits", "refunds"},
    "breakdown": {"spending", "income", "credits", "debits", "refunds"},
    "compare": {"spending", "income", "credits", "debits", "refunds", "net_spending"},
    "list": {"spending", "income", "credits", "debits", "refunds", "net_spending", "transactions"},
    "largest": {"spending", "income", "credits", "debits", "refunds", "transactions"},
    "duplicates": {"spending"},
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
        return transaction.direction == "credit" and is_income_kind(transaction.kind)
    if metric == "refunds":
        return transaction.direction == "credit" and transaction.kind == "refund"
    if metric == "net_spending":
        return (
            transaction.direction == "credit" and transaction.kind == "refund"
            or transaction.direction == "debit" and transaction.kind != "internal_transfer"
        )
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
        "week": f"{transaction.date.isocalendar().year}-W{transaction.date.isocalendar().week:02d}",
        "date": day,
        "weekday": transaction.date.strftime("%A"),
    }


def selected_rows(transactions: list[Transaction], metric: str, scope: StatementScope) -> list[Transaction]:
    values = scope.model_dump(exclude_none=True, exclude={"start_date", "end_date", "amount", "amount_range"})
    filters = {name: normalized_label(value) for name, value in values.items()}
    rows = []
    for transaction in transactions:
        if not matches_metric(transaction, metric):
            continue
        if scope.start_date and transaction.date < scope.start_date:
            continue
        if scope.end_date and transaction.date > scope.end_date:
            continue
        if scope.month and transaction.date.strftime("%Y-%m") != scope.month:
            continue
        if scope.amount and not AMOUNT_OPERATORS[scope.amount.operator](
            transaction.amount_paise, scope.amount.rupees * 100
        ):
            continue
        if scope.amount_range:
            amount = Decimal(transaction.amount_paise)
            minimum = scope.amount_range.minimum_rupees
            maximum = scope.amount_range.maximum_rupees
            if minimum is not None and amount < minimum * 100:
                continue
            if maximum is not None and amount > maximum * 100:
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
    values = scope.model_dump(mode="json", exclude_none=True, exclude={"amount", "amount_range"})
    parts = [f"{name.replace('_', ' ')}: {display_text(value)}" for name, value in values.items()]
    if scope.amount:
        symbols = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "eq": "="}
        parts.append(f"amount {symbols[scope.amount.operator]} ₹{scope.amount.rupees:,.2f}")
    if scope.amount_range:
        minimum = scope.amount_range.minimum_rupees
        maximum = scope.amount_range.maximum_rupees
        if minimum is not None and maximum is not None:
            parts.append(f"amount between ₹{minimum:,.2f} and ₹{maximum:,.2f} (inclusive)")
        elif minimum is not None:
            parts.append(f"amount ≥ ₹{minimum:,.2f}")
        elif maximum is not None:
            parts.append(f"amount ≤ ₹{maximum:,.2f}")
    return ", ".join(parts) or "whole statement"


def ranked_groups(
    totals: Counter, limit: int | None, direction: str = "highest"
) -> list[tuple[str, int]]:
    if not totals:
        return []
    if direction == "none":
        ordered = sorted(totals.items())
        return ordered if limit is None else ordered[:limit]
    amount_key = (lambda item: item[1]) if direction == "lowest" else (lambda item: -item[1])
    ordered = sorted(totals.items(), key=lambda item: (amount_key(item), item[0]))
    if limit is None:
        return ordered
    cutoff = ordered[min(limit, len(ordered)) - 1][1]
    include = (lambda amount: amount <= cutoff) if direction == "lowest" else (lambda amount: amount >= cutoff)
    return [(name, amount) for name, amount in ordered if include(amount)]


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


def unclassified_category_note(
    transactions: list[Transaction], metric: str, scope: StatementScope
) -> str | None:
    if metric != "spending" or not scope.category or scope.category.casefold() == "uncategorized":
        return None
    broader_scope = scope.model_copy(update={"category": None})
    unclassified = [
        row for row in selected_rows(transactions, metric, broader_scope)
        if spending_category(row).casefold() == "uncategorized"
    ]
    if not unclassified:
        return None
    amount = sum(row.amount_paise for row in unclassified)
    debit_label = "debit" if len(unclassified) == 1 else "debits"
    return (
        f"No transactions are labeled {display_text(scope.category)} ({scope_label(scope)}). "
        f"The statement has {len(unclassified)} uncategorized {debit_label} totaling {rupees(amount)} "
        "in that selection, so it cannot confirm whether they belong to the requested category."
    )


def classification_note(rows: list[Transaction], metric: str) -> str | None:
    if metric == "spending":
        untyped = [row for row in rows if row.direction == "debit" and not row.kind]
        if untyped:
            amount = sum(row.amount_paise for row in untyped)
            return (
                f"Gross spending includes {len(untyped)} debit(s) totaling {rupees(amount)} "
                "with no transaction_kind. Any unmarked transfers remain included."
            )

    if metric not in {"income", "refunds", "net_spending"}:
        return None

    unknown_credits = [
        row for row in rows
        if row.direction == "credit" and row.kind not in KNOWN_CREDIT_KINDS
    ]
    notes = []
    if unknown_credits:
        amount = sum(row.amount_paise for row in unknown_credits)
        count = len(unknown_credits)
        if metric == "income":
            notes.append(
                f"The recorded-income total excludes {count} credit(s) totaling {rupees(amount)} "
                "with blank or unfamiliar transaction_kind labels; they could include earnings."
            )
        elif metric == "refunds":
            notes.append(
                f"The refund total excludes {count} credit(s) totaling {rupees(amount)} "
                "with blank or unfamiliar transaction_kind labels; they could include refunds."
            )
        else:
            notes.append(
                f"The net total does not subtract {count} credit(s) totaling {rupees(amount)} "
                "with blank or unfamiliar transaction_kind labels; they could include adjustments."
            )

    reversals = [row for row in rows if row.direction == "credit" and row.kind == "reversal"]
    if reversals and metric in {"refunds", "net_spending"}:
        amount = sum(row.amount_paise for row in reversals)
        if metric == "refunds":
            notes.append(
                f"{len(reversals)} reversal credit(s) totaling {rupees(amount)} are classified separately, not as refunds."
            )
        else:
            notes.append(
                f"The net total subtracts refunds only; it does not subtract {len(reversals)} reversal credit(s) "
                f"totaling {rupees(amount)}."
            )
    return " ".join(notes) or None


def add_answer_notes(result: dict, *notes: str | None) -> dict:
    note = " ".join(dict.fromkeys(value for value in notes if value))
    if note:
        result["answer"] = f"{result['answer']} {note}"
    return result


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

    group_name = {"date_hour": "date", "hour": "hour of day", "week": "ISO week"}.get(group, group.replace("_", " "))
    heading = f"{label} by {group_name}" if query.rank_direction == "none" else (
        f"{'Lowest' if query.rank_direction == 'lowest' else 'Highest'} {label.lower()} by {group_name}"
    )
    lines = [f"{heading} ({scope}):"]
    group_limit = None if query.include_all_groups else query.limit
    ranked = ranked_groups(totals, group_limit, query.rank_direction)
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
    scoped_rows = selected_rows(transactions, "transactions", query.scope)
    rows = [row for row in scoped_rows if matches_metric(row, metric)]
    total = metric_total(rows, query.metric)
    scope = scope_label(query.scope)
    label = METRIC_LABELS[metric]
    classification = None if operation == "duplicates" else classification_note(scoped_rows, metric)

    if operation == "compare":
        overrides = query.comparison.model_dump(exclude_unset=True)
        first = query.scope.model_dump()
        if {"month", "start_date", "end_date"} & overrides.keys():
            first.update(month=None, start_date=None, end_date=None)
        other_scope = StatementScope.model_validate({**first, **overrides})
        other_scope_rows = selected_rows(transactions, "transactions", other_scope)
        other = [row for row in other_scope_rows if matches_metric(row, metric)]
        other_total = metric_total(other, query.metric)
        comparison = scope_label(other_scope)
        category_notes = []
        if query.scope.category or other_scope.category:
            category_rows = list({row.line: row for row in [*rows, *other]}.values())
            category_notes = [
                inferred_category_note(category_rows),
                uncategorized_spending_note(category_rows),
            ]
        if not rows or not other:
            missing_scope = query.scope if not rows else other_scope
            missing = scope if not rows else comparison
            note = unclassified_category_note(transactions, metric, missing_scope)
            if not note:
                note = f"No matching transactions for {missing}."
            return add_answer_notes(
                {"answer": f"{note} I couldn’t compare the two selections."},
                classification,
                classification_note(other_scope_rows, metric),
                *category_notes,
            )
        difference = abs(total - other_total)
        higher = scope if total > other_total else comparison
        change = f"The total was {rupees(difference)} higher for {higher}." if difference else "The totals were equal."
        return add_answer_notes({
            "answer": f"{label}: {rupees(total)} for {scope} vs {rupees(other_total)} for {comparison}. "
                      f"{change}",
            "amount_paise": total, "comparison_amount_paise": other_total,
        }, classification, classification_note(other_scope_rows, metric), *category_notes)
    if operation == "count":
        answer = f"{len(rows)} matching transactions ({scope}, {label.lower()})."
        if not rows:
            note = unclassified_category_note(transactions, metric, query.scope)
            if note:
                answer += f" {note}"
        return add_answer_notes(
            {"answer": answer, "count": len(rows)},
            classification,
            *category_result_notes(query, rows),
        )
    if not rows:
        note = unclassified_category_note(transactions, metric, query.scope)
        answer = note or f"No matching transactions for {scope} ({label.lower()})."
        return add_answer_notes(
            {"answer": answer, "count": 0},
            classification,
            *category_result_notes(query, rows),
        )
    if operation in {"total", "average"}:
        amount = Decimal(total) / len(rows) if operation == "average" else total
        label = f"Average {label.lower()} per transaction" if operation == "average" else label
        answer = f"{label} ({scope}): {rupees(amount)}."
        if query.scope.transaction_kind == "purchase" and query.metric == "spending":
            broader_scope = query.scope.model_copy(update={"transaction_kind": None})
            broader_rows = selected_rows(transactions, query.metric, broader_scope)
            unclassified = [row for row in broader_rows if not row.kind]
            if unclassified:
                amount = sum(row.amount_paise for row in unclassified)
                answer += (
                    f" Excluded {len(unclassified)} debit transaction(s) totaling {rupees(amount)} "
                    "because transaction_kind was blank."
                )
        return add_answer_notes(
            {"answer": answer, "count": len(rows), "total_paise": total},
            classification,
            *category_result_notes(query, rows),
        )
    if operation == "breakdown":
        return add_answer_notes(
            spending_breakdown(rows, query, label, scope),
            classification,
            *category_result_notes(query, rows),
        )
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
    if operation == "duplicates":
        duplicate_lines = {line for group in groups for line in group["lines"]}
        result = {
            "answer": "\n".join([heading, *lines]),
            "count": len(groups),
            "duplicate_transaction_count": len(duplicate_lines),
            "extra_duplicate_count": sum(max(0, len(group["lines"]) - 1) for group in groups),
        }
    else:
        result = {"answer": "\n".join([heading, *lines])}
    return add_answer_notes(
        result,
        classification,
        *category_result_notes(query, rows),
    )


def category_result_notes(query: StatementQuery, rows: list[Transaction]) -> list[str | None]:
    """Disclose when category answers rely on text-based guesses or uncategorized rows."""
    if not query.scope.category and not (
        query.operation == "breakdown" and query.group_by == "category"
    ):
        return []
    return [inferred_category_note(rows), uncategorized_spending_note(rows)]


def metric_total(rows: list[Transaction], metric: str) -> int:
    return sum(
        -row.amount_paise if metric == "net_spending" and row.direction == "credit"
        else row.amount_paise
        for row in rows
    )
