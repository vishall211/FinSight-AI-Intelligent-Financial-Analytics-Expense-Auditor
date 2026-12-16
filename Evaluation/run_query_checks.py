"""Run deterministic query checks across generated financial datasets."""

import argparse
import csv
from itertools import combinations
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from random import Random
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent.statement_profile import statement_profile_answer
from src.agent.query_planner import (
    PeriodError,
    comparison_arguments,
    ground_query,
    searchable_text,
    total_arguments,
    unsupported_transaction_request,
    whole_statement_rank,
)
from src.agent.query_engine import StatementQuery, query_statement_rows, rupees
from src.audit import is_income_kind, spending_category
from src.transactions import StatementError, parse_date, parse_transaction, read_statement


@dataclass
class Result:
    family: str
    case: str
    passed: bool
    detail: str


def generated_transactions(seed: int, count: int):
    rng = Random(seed)
    merchants = ["Market One", "Transit Co", "Cinema House", "Cloud Music", "Book Shop"]
    categories = ["Groceries", "Transport", "Entertainment", "Subscriptions", "Shopping"]
    rows = []
    for index in range(count):
        credit = rng.random() < 0.22
        if credit:
            kind = rng.choices(
                ("income", "salary", "payroll", "dividend", "refund", "reversal", "cashback", ""),
                weights=(24, 15, 12, 8, 20, 7, 8, 6),
            )[0]
        else:
            kind = "installment payment" if rng.random() < 0.12 else "purchase"
        month_index = rng.randrange(12)
        year = 2024 + month_index // 12
        month = month_index % 12 + 1
        day = rng.randrange(1, 28)
        merchant_index = rng.randrange(len(merchants))
        amount_paise = rng.randrange(100, 250_000)
        rows.append(parse_transaction({
            "date": date(year, month, day).isoformat(),
            "description": merchants[merchant_index],
            "amount": f"{Decimal(amount_paise) / 100:.2f}",
            "type": "credit" if credit else "debit",
            "reference": f"R{index:06d}",
            "merchant": merchants[merchant_index],
            "category": categories[merchant_index],
            "account_label": "Main",
            "transaction_kind": kind,
            "payment_method": rng.choice(["upi", "card", "cash", "ach"]),
            "transaction_time": f"{rng.randrange(24):02d}:{rng.randrange(60):02d}:00",
        }, index + 2))
    return rows


def minimal_csv_transactions():
    """Build a statement with only date, description, amount, and type."""
    rows = []
    monthly_transactions = (
        ("Fresh Basket groceries", "100.00", "debit"),
        ("Corner Mart groceries", "50.00", "debit"),
        ("Coffee Corner cafe", "15.00", "debit"),
        ("City Metro card top-up", "20.00", "debit"),
        ("Monthly payroll", "2000.00", "credit"),
        ("Book Lane partial refund", "25.00", "credit"),
    )
    for month in range(1, 4):
        for description, amount, direction in monthly_transactions:
            rows.append(parse_transaction({
                "date": f"2025-{month:02d}-15",
                "description": description,
                "amount": amount,
                "type": direction,
            }, len(rows) + 2))
    return rows


def check_minimal_csv_behavior(rows) -> list[Result]:
    """Check answers and missing-field disclosures on a four-column statement."""
    results = []

    def totals_match_source_rows():
        debits = [row for row in rows if row.direction == "debit"]
        total = query_result(rows, {"operation": "total", "metric": "spending"})
        average = query_result(rows, {"operation": "average", "metric": "debits"})
        assert total["total_paise"] == sum(row.amount_paise for row in debits)
        assert average["total_paise"] == sum(row.amount_paise for row in debits)
        assert average["count"] == len(debits)
        return f"{len(rows)} rows · gross spending {total['answer']}"

    results.append(outcome("minimal-csv", "totals from the four required columns", totals_match_source_rows))

    def missing_labels_are_disclosed():
        methods = statement_profile_answer("Which payment methods did I use?", rows)
        merchants = statement_profile_answer("Which merchant appears most frequently?", rows)
        income = statement_profile_answer("What is the monthly salary?", rows)
        assert "No payment methods are recorded" in methods
        assert f"{len(rows)} transaction(s) have no value" in methods
        assert "no merchant values" in merchants
        assert "could include earnings" in income
        return "Missing optional fields disclosed; unclassified credits not treated as salary"

    results.append(outcome("minimal-csv", "unknown optional fields", missing_labels_are_disclosed))

    def unsupported_fields_are_not_guessed():
        hourly = query_result(rows, {
            "operation": "breakdown", "metric": "spending", "group_by": "hour",
        })
        category_answer = statement_profile_answer(
            "Am I spending more on groceries or entertainment?", rows,
        )
        assert "no recorded times" in hourly["answer"].casefold()
        assert "Entertainment is not a defined category" in category_answer
        assert "Should I compare" in category_answer
        return "No time data; missing category requires clarification"

    results.append(outcome("minimal-csv", "unsupported time and category detail", unsupported_fields_are_not_guessed))

    def missing_fields_name_the_selected_row():
        answer = statement_profile_answer("Which fields are missing from line 2?", rows)
        assert "transaction_time" in answer
        assert "merchant" in answer
        assert "payment_method" in answer
        return answer

    results.append(outcome("minimal-csv", "missing fields on a transaction", missing_fields_name_the_selected_row))

    def no_optional_values_were_invented():
        assert all(not row.merchant for row in rows)
        assert all(not row.payment_method for row in rows)
        assert all(not row.account_label for row in rows)
        assert all(not row.transaction_time for row in rows)
        return "merchant, payment method, account, and time remain blank"

    results.append(outcome("minimal-csv", "optional fields stay unknown", no_optional_values_were_invented))
    return results


def minimal_model_cases(rows) -> list[dict[str, str]]:
    months = sorted({row.date.strftime("%Y-%m") for row in rows})
    first, middle, last = months[0], months[len(months) // 2], months[-1]
    cases = [
        {
            "question": f"How much did I spend on Groceries in {middle}?",
            "operation": "total", "metric": "spending",
            "scope_json": json.dumps({"month": middle, "category": "Groceries"}),
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": f"Compare Groceries spending in {first} and {last}.",
            "operation": "compare", "metric": "spending",
            "scope_json": json.dumps({"month": first, "category": "Groceries"}),
            "comparison_json": json.dumps({"month": last}),
            "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": "Break down my spending by month.",
            "operation": "breakdown", "metric": "spending", "scope_json": "{}",
            "comparison_json": "", "group_by": "month", "rank_direction": "none", "limit": "5",
        },
        {
            "question": f"What was my net spending after refunds in {middle}?",
            "operation": "total", "metric": "net_spending",
            "scope_json": json.dumps({"month": middle}), "comparison_json": "",
            "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": f"List transactions in {middle}.",
            "operation": "list", "metric": "transactions",
            "scope_json": json.dumps({"month": middle}), "comparison_json": "",
            "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": "What was the weather yesterday?",
            "operation": "unsupported", "metric": "spending", "scope_json": "{}",
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
    ]
    return cases


def check_minimal_csv_model_cases(rows) -> list[Result]:
    """Check live interpretation using only the four required CSV columns."""
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="finsight-minimal-eval-") as folder:
        root = Path(folder)
        statement_path = root / "minimal_statement.csv"
        case_path = root / "minimal_cases.csv"
        with statement_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=("date", "description", "amount", "type"))
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    "date": row.date.isoformat(), "description": row.description,
                    "amount": f"{Decimal(row.amount_paise) / 100:.2f}", "type": row.direction,
                })
        with case_path.open("w", encoding="utf-8", newline="") as output:
            fields = [
                "question", "operation", "metric", "scope_json", "comparison_json",
                "group_by", "rank_direction", "limit",
            ]
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows(minimal_model_cases(rows))
        imported_rows = read_statement(statement_path)
        return check_model_cases(case_path, imported_rows)


def outcome(family: str, case: str, fn) -> Result:
    try:
        detail = str(fn())
        return Result(family, case, True, detail)
    except Exception as error:  # report each failed generated case
        return Result(family, case, False, f"{type(error).__name__}: {error}")


def query_result(rows, spec):
    return query_statement_rows(rows, StatementQuery.model_validate(spec))


def check_query_calculations(rows) -> list[Result]:
    results = []
    for metric, predicate in {
        "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
        "debits": lambda row: row.direction == "debit",
        "credits": lambda row: row.direction == "credit",
        "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
        "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
    }.items():
        expected = sum(row.amount_paise for row in rows if predicate(row))
        for operation in ("total", "count", "average"):
            def run(operation=operation, metric=metric, expected=expected):
                result = query_result(rows, {"operation": operation, "metric": metric})
                if operation == "count":
                    assert result["count"] == sum(predicate(row) for row in rows)
                else:
                    assert result["total_paise"] == expected
                return result["answer"]
            results.append(outcome(f"{metric}:{operation}", "whole statement", run))

    available_months = sorted({row.date.strftime("%Y-%m") for row in rows})
    for month in available_months:
        for metric, predicate in {
            "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
            "debits": lambda row: row.direction == "debit",
            "credits": lambda row: row.direction == "credit",
            "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
            "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
        }.items():
            expected_rows = [row for row in rows if predicate(row) and row.date.strftime("%Y-%m") == month]
            expected = sum(row.amount_paise for row in expected_rows)
            def run(month=month, metric=metric, expected=expected, count=len(expected_rows)):
                result = query_result(rows, {"operation": "total", "metric": metric, "scope": {"month": month}})
                if count == 0:
                    assert result["count"] == 0
                else:
                    assert result["total_paise"] == expected, (result, expected)
                return result["answer"]
            results.append(outcome(f"{metric}:month", month, run))

    for field in ("category", "merchant", "payment_method", "account", "transaction_kind", "month", "date", "weekday"):
        def run(field=field):
            result = query_result(rows, {"operation": "breakdown", "metric": "spending", "group_by": field, "limit": 1})
            expected = Counter()
            for row in rows:
                if row.direction == "debit" and row.kind != "internal_transfer":
                    value = {
                        "category": spending_category(row), "merchant": row.merchant or row.description,
                        "payment_method": row.payment_method, "account": row.account_label,
                        "transaction_kind": row.kind, "month": row.date.strftime("%Y-%m"),
                        "date": row.date.isoformat(), "weekday": row.date.strftime("%A"),
                    }[field]
                    expected[value] += row.amount_paise
            top_value = min(expected.items(), key=lambda item: (-item[1], item[0]))
            assert result["groups"][0] == {"label": top_value[0], "amount_paise": top_value[1]}
            return result["answer"]
        results.append(outcome("breakdown", field, run))

    for direction in ("highest", "lowest"):
        def run(direction=direction):
            result = query_result(rows, {
                "operation": "breakdown", "metric": "spending", "group_by": "date",
                "rank_direction": direction, "limit": 1,
            })
            daily = Counter()
            for row in rows:
                if row.direction == "debit" and row.kind != "internal_transfer":
                    daily[row.date.isoformat()] += row.amount_paise
            key = min(daily.items(), key=lambda item: ((item[1] if direction == "lowest" else -item[1]), item[0]))
            assert result["groups"][0] == {"label": key[0], "amount_paise": key[1]}
            return result["answer"]
        results.append(outcome(f"ranking:{direction}", "date", run))
    results.extend(check_combined_filter_calculations(rows))
    results.extend(check_all_filter_combinations(rows))
    return results


def check_statement_calculations(rows) -> list[Result]:
    """Verify core totals against any imported statement, including sparse ones."""
    results = []
    predicates = {
        "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
        "debits": lambda row: row.direction == "debit",
        "credits": lambda row: row.direction == "credit",
        "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
        "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
    }
    for metric, predicate in predicates.items():
        matching = [row for row in rows if predicate(row)]
        expected_total = sum(row.amount_paise for row in matching)

        def check_total(metric=metric, matching=matching, expected_total=expected_total):
            result = query_result(rows, {"operation": "total", "metric": metric})
            if matching:
                assert result.get("total_paise") == expected_total, result
                expected_amount = f"₹{Decimal(expected_total) / 100:,.2f}"
                assert expected_amount in result["answer"], result["answer"]
            else:
                assert result.get("count") == 0, result
            return result["answer"]

        results.append(outcome("uploaded-total", metric, check_total))

        def check_count(metric=metric, matching=matching):
            result = query_result(rows, {"operation": "count", "metric": metric})
            assert result["count"] == len(matching), result
            return result["answer"]

        results.append(outcome("uploaded-count", metric, check_count))

        def check_average(metric=metric, matching=matching, expected_total=expected_total):
            result = query_result(rows, {"operation": "average", "metric": metric})
            assert result["count"] == len(matching), result
            if matching:
                assert result["total_paise"] == expected_total, result
                expected_average = Decimal(expected_total) / len(matching) / 100
                assert f"₹{expected_average:,.2f}" in result["answer"], result["answer"]
            return result["answer"]

        results.append(outcome("uploaded-average", metric, check_average))

    def check_transaction_count():
        result = query_result(rows, {"operation": "count", "metric": "transactions"})
        assert result["count"] == len(rows), result
        return result["answer"]

    results.append(outcome("uploaded-count", "all transactions", check_transaction_count))

    expected_months = Counter()
    for row in rows:
        if row.direction == "debit" and row.kind != "internal_transfer":
            expected_months[row.date.strftime("%Y-%m")] += row.amount_paise
    if expected_months:
        def check_monthly_spending():
            grouped = query_result(rows, {
                "operation": "breakdown", "metric": "spending", "group_by": "month", "limit": 20,
            })
            sorted_months = sorted(expected_months.items(), key=lambda item: (-item[1], item[0]))
            cutoff = sorted_months[min(20, len(sorted_months)) - 1][1]
            expected_top = {
                month: amount for month, amount in expected_months.items() if amount >= cutoff
            }
            actual_top = {
                group["label"]: group["amount_paise"] for group in grouped["groups"]
            }
            assert actual_top == expected_top, grouped
            return grouped["answer"]

        results.append(outcome(
            "uploaded-breakdown", "monthly spending",
            check_monthly_spending,
        ))
    return results


def check_agent_smoke_cases(statement: Path, rows) -> list[Result]:
    """Run representative questions through the actual CLI and its local MCP tools."""
    spending_rows = [
        row for row in rows
        if row.direction == "debit" and row.kind != "internal_transfer"
    ]
    cases: list[tuple[str, list[str], str | None]] = []

    months = sorted({row.date.strftime("%Y-%m") for row in spending_rows})
    if months:
        month = months[0]
        result = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"month": month},
        })
        cases.append((
            f"How much did I spend in {month}?", [rupees(result["total_paise"])], "monthly_burn",
        ))
        balance_month = months[-1]
        balance_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"month": balance_month},
        })
        cases.append((
            f"How much did I spend in {balance_month}, and what is my current account balance?",
            [rupees(balance_total["total_paise"]), "no opening balance"], None,
        ))

        count_intents = (
            (
                "How many outgoing transactions appear in {period}?", "debits",
                lambda row: row.direction == "debit",
            ),
            (
                "How many refund transactions were credited in {period}?", "refunds",
                lambda row: row.direction == "credit" and row.kind == "refund",
            ),
            (
                "How many salary or earnings deposits were recorded in {period}?", "income",
                lambda row: row.direction == "credit" and is_income_kind(row.kind),
            ),
        )
        for template, metric, matches_metric in count_intents:
            available = [
                candidate for candidate in months
                if any(row.date.strftime("%Y-%m") == candidate and matches_metric(row) for row in rows)
            ]
            if not available:
                continue
            count_month = available[0]
            question = template.format(period=date.fromisoformat(f"{count_month}-01").strftime("%B %Y"))
            result = query_result(rows, {
                "operation": "count", "metric": metric, "scope": {"month": count_month},
            })
            cases.append((question, [str(result["count"])], "query_statement"))

        ranking_question = "In which date did I spend the least?"
        ranking = whole_statement_rank(ranking_question.casefold())
        if ranking:
            result = query_result(rows, ranking)
            fragments = [
                fragment
                for group in result["groups"]
                for fragment in (group["label"], rupees(group["amount_paise"]))
            ]
            cases.append((ranking_question, fragments, "query_statement"))

        year = max(row.date.year for row in spending_rows)
        weekly_question = f"How much did I spend each week in {year}?"
        weekly_plan = ground_query(
            {"operation": "total", "metric": "spending", "scope": {}},
            weekly_question.casefold(), weekly_question.casefold(), months,
        )
        weekly_result = query_result(rows, weekly_plan)
        weekly_fragments = [
            fragment
            for group in weekly_result["groups"]
            for fragment in (group["label"], rupees(group["amount_paise"]))
        ]
        cases.append((weekly_question, weekly_fragments, "query_statement"))

        transfer_row = next((
            row for row in rows
            if row.direction == "debit"
            and row.payment_method
            and "transfer" in (row.merchant or row.description).casefold()
        ), None)
        if transfer_row:
            merchant = transfer_row.merchant or transfer_row.description
            month = transfer_row.date.strftime("%Y-%m")
            method = transfer_row.payment_method.replace("_", " ")
            question = f"How much did I spend at {merchant} by {method} in {month}?"
            expected = query_result(rows, {
                "operation": "total", "metric": "spending",
                "scope": {
                    "merchant": merchant,
                    "payment_method": transfer_row.payment_method,
                    "month": month,
                },
            })
            cases.append((question, [expected["answer"].splitlines()[0]], "query_statement"))

    category_result = query_result(rows, {
        "operation": "breakdown", "metric": "spending", "group_by": "category", "limit": 1,
    })
    if category_result.get("groups"):
        fragments = [
            fragment
            for group in category_result["groups"]
            for fragment in (group["label"], rupees(group["amount_paise"]))
        ]
    else:
        fragments = ["There was no spending in the selected statement."]
    if "inferred from merchant or description text" in category_result["answer"]:
        fragments.append("inferred from merchant or description text")
    if "remain Uncategorized" in category_result["answer"]:
        fragments.append("remain Uncategorized")
    cases.append(("Where did I spend the most?", fragments, "categorize_csv"))

    paraphrased_rankings = (
        ("Where did most of my money go?", "category", "spending", "highest"),
        ("What was my biggest expense bucket?", "category", "spending", "highest"),
        ("Which month was my priciest?", "month", "spending", "highest"),
        ("What was the least expensive day?", "date", "spending", "lowest"),
    )
    for question, group_by, metric, direction in paraphrased_rankings:
        plan = whole_statement_rank(question.casefold())
        expected = query_result(rows, plan)
        answer_fragments = [
            fragment
            for group in expected.get("groups", [])
            for fragment in (group["label"], rupees(group["amount_paise"]))
        ]
        cases.append((question, answer_fragments, "query_statement"))

    for question in (
        "Top 3 categories by spending",
        "Top three merchants by total spending",
    ):
        plan = whole_statement_rank(question.casefold())
        if not plan:
            continue
        expected = query_result(rows, plan)
        if expected.get("groups"):
            answer_fragments = [
                fragment
                for group in expected["groups"]
                for fragment in (group["label"], rupees(group["amount_paise"]))
            ]
            cases.append((question, answer_fragments, "query_statement"))

    if len(months) >= 2:
        first_month, second_month = months[0], months[-1]
        first_name = date.fromisoformat(f"{first_month}-01").strftime("%B %Y")
        second_name = date.fromisoformat(f"{second_month}-01").strftime("%B %Y")
        outgoings_question = f"Compare my outgoings in {first_name} and {second_name}."
        outgoings_plan = comparison_arguments(
            outgoings_question.casefold(), months,
            {"category": sorted({spending_category(row) for row in rows})},
        )
        if outgoings_plan:
            expected = query_result(rows, outgoings_plan)
            cases.append((
                outgoings_question,
                [rupees(expected["amount_paise"]), rupees(expected["comparison_amount_paise"])],
                "query_statement",
            ))

    credits_months = sorted({
        row.date.strftime("%Y-%m") for row in rows if row.direction == "credit"
    })
    if credits_months:
        credits_month = credits_months[0]
        credits_question = f"How much cash came in during {credits_month}?"
        credits_result = query_result(rows, {
            "operation": "total", "metric": "credits", "scope": {"month": credits_month},
        })
        cases.append((
            credits_question, [rupees(credits_result["total_paise"])], "query_statement",
        ))

    category_breakdown = query_result(rows, {
        "operation": "breakdown", "metric": "spending", "group_by": "category",
        "rank_direction": "none", "limit": 20, "include_all_groups": True,
    })
    category_breakdown_fragments = [
        fragment
        for group in category_breakdown.get("groups", [])
        for fragment in (group["label"], rupees(group["amount_paise"]))
    ]
    for note in ("inferred from merchant or description text", "remain Uncategorized"):
        if note in category_breakdown["answer"]:
            category_breakdown_fragments.append(note)
    if category_breakdown_fragments:
        cases.append((
            "Break down my spending by category.", category_breakdown_fragments, "query_statement",
        ))

    inferred_categories = sorted({
        spending_category(row) for row in spending_rows
        if not row.category and spending_category(row) != "Uncategorized"
    }, key=str.casefold)
    if inferred_categories:
        category = inferred_categories[0]
        inferred_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"category": category},
        })
        cases.append((
            f"How much did I spend on {category}?",
            [rupees(inferred_total["total_paise"]), "inferred from merchant or description text"],
            "query_statement",
        ))

    available_categories = sorted({
        spending_category(row) for row in spending_rows
    }, key=str.casefold)
    if len(available_categories) >= 2:
        first_category, second_category = available_categories[:2]
        multiple_categories_question = (
            f"How much did I spend on {first_category} and {second_category}?"
        )
        cases.append((
            multiple_categories_question,
            ["names multiple category values", first_category, second_category,
            "filter on one at a time"],
            "query_statement",
        ))
        comparison_question = (
            f"Compare spending on {first_category} and {second_category}."
        )
        comparison = query_result(rows, {
            "operation": "compare", "metric": "spending",
            "scope": {"category": first_category},
            "comparison": {"category": second_category},
        })
        cases.append((
            comparison_question,
            [rupees(comparison["amount_paise"]), rupees(comparison["comparison_amount_paise"])],
            "query_statement",
        ))

    payment_methods = {
        row.payment_method.casefold(): row.payment_method
        for row in rows if row.payment_method
    }
    if len(payment_methods) >= 2:
        first_method, second_method = sorted(payment_methods.values(), key=str.casefold)[:2]
        question = f"How much did I spend using {first_method} and {second_method}?"
        cases.append((
            question,
            ["names multiple payment method values", first_method, second_method,
            "filter on one at a time"],
            "query_statement",
        ))
    category_labels = {
        category.casefold(): category for category in available_categories
    }
    overlapping_labels = sorted(category_labels.keys() & payment_methods.keys())
    if overlapping_labels:
        label = category_labels[overlapping_labels[0]]
        cases.append((
            f"How much did I spend on {label}?",
            [f"'{label}' appears as both a category and a payment method", "Which field did you mean?"],
            "query_statement",
        ))
        category_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"category": label},
        })
        cases.append((
            f"How much did I spend on {label} category?",
            [rupees(category_total["total_paise"])], "query_statement",
        ))
        method = payment_methods[overlapping_labels[0]]
        method_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"payment_method": method},
        })
        cases.append((
            f"How much did I spend by {method}?",
            [rupees(method_total["total_paise"])], "query_statement",
        ))
    merchants = {
        (row.merchant or row.description).casefold(): (row.merchant or row.description)
        for row in rows if row.merchant or row.description
    }
    if len(merchants) >= 2:
        first_merchant, second_merchant = sorted(merchants.values(), key=str.casefold)[:2]
        question = f"How much did I spend at {first_merchant} or {second_merchant}?"
        cases.append((
            question,
            ["names multiple merchant values", first_merchant, second_merchant,
            "filter on one at a time"],
            "query_statement",
        ))
    accounts = {
        row.account_label.casefold(): row.account_label
        for row in rows if row.account_label
    }
    account_labels = sorted(accounts.values(), key=str.casefold)
    if len(account_labels) >= 2:
        first_account, second_account = account_labels[:2]
        question = f"How much did I spend from {first_account} or {second_account} account?"
        cases.append((
            question,
            ["names multiple account values", first_account, second_account,
            "filter on one at a time"],
            "query_statement",
        ))

    transaction_kinds = sorted({row.kind for row in rows if row.kind}, key=str.casefold)
    if len(transaction_kinds) >= 2:
        first_kind, second_kind = transaction_kinds[:2]
        question = (
            f"How much did I spend on transactions marked as {first_kind} or {second_kind}?"
        )
        cases.append((
            question,
            ["names multiple transaction kind values", first_kind, second_kind,
            "filter on one at a time"],
            "query_statement",
        ))

    references = sorted({row.reference for row in rows if row.reference}, key=str.casefold)
    if len(references) >= 2:
        first_reference, second_reference = references[:2]
        question = f"How much did I spend with reference {first_reference} or {second_reference}?"
        cases.append((
            question,
            ["names multiple reference values", first_reference, second_reference,
            "filter on one at a time"],
            "query_statement",
        ))

    overlapping_merchants_accounts = sorted(merchants.keys() & accounts.keys())
    if overlapping_merchants_accounts:
        key = overlapping_merchants_accounts[0]
        label = merchants[key]
        cases.append((
            f"How much did I spend from {label}?",
            [f"'{label}' appears as both a merchant and an account", "Which field did you mean?"],
            "query_statement",
        ))
        merchant_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"merchant": label},
        })
        cases.append((
            f"How much did I spend at {label}?",
            [rupees(merchant_total["total_paise"])], "query_statement",
        ))
        account = accounts[key]
        account_total = query_result(rows, {
            "operation": "total", "metric": "spending", "scope": {"account": account},
        })
        cases.append((
            f"How much did I spend from {account} account?",
            [rupees(account_total["total_paise"])], "query_statement",
        ))
    if len(available_categories) >= 2:
        category_question = (
            f"Am I spending more on {available_categories[0]} or {available_categories[1]}?"
        )
        category_answer = statement_profile_answer(category_question.casefold(), rows)
        if category_answer:
            cases.append((category_question, [category_answer], "statement profile"))

    normalized_categories = {category.casefold() for category in available_categories}
    if {"groceries", "dining"} <= normalized_categories:
        ambiguous_comparison = "Am I spending more on Groceries or food?"
        comparison_answer = statement_profile_answer(ambiguous_comparison.casefold(), rows)
        if comparison_answer:
            cases.append((ambiguous_comparison, [comparison_answer], "statement profile"))
        cases.append((
            "How much did I spend on food?",
            ["This statement has both Groceries and Dining", "could refer to either"],
            "query_statement",
        ))

    comparable_months = [
        month for month in months
        if any(row.date.strftime("%Y-%m") == month for row in spending_rows)
    ]
    if len(comparable_months) >= 2:
        first, second = comparable_months[:2]
        question = f"Compare spending in {first} and {second}."
        comparison = query_result(rows, {
            "operation": "compare", "metric": "spending",
            "scope": {"month": first}, "comparison": {"month": second},
        })
        cases.append((
            question,
            [rupees(comparison["amount_paise"]), rupees(comparison["comparison_amount_paise"])],
            "query_statement",
        ))

        compound_question = (
            f"Compare gross spending in {first} and {second}, and tell me my net worth."
        )
        cases.append((
            compound_question,
            [
                rupees(comparison["amount_paise"]),
                rupees(comparison["comparison_amount_paise"]),
                "cannot determine net worth",
            ],
            None,
        ))

        net_months = [
            month for month in months
            if any(
                row.date.strftime("%Y-%m") == month
                and (row.direction == "debit" and row.kind != "internal_transfer"
                     or row.direction == "credit" and row.kind == "refund")
                for row in rows
            )
        ]
        if len(net_months) >= 2:
            first_net, second_net = net_months[:2]
            net_comparison = query_result(rows, {
                "operation": "compare", "metric": "net_spending",
                "scope": {"month": first_net}, "comparison": {"month": second_net},
            })
            question = (
                f"Compare net spending after refunds in {first_net} and {second_net}."
            )
            cases.append((
                question,
                [
                    rupees(net_comparison["amount_paise"]),
                    rupees(net_comparison["comparison_amount_paise"]),
                ],
                "query_statement",
            ))

    combined_row = next((
        row for row in spending_rows
        if row.merchant and row.payment_method
        and spending_category(row).casefold() != "uncategorized"
    ), None)
    if combined_row is None:
        combined_row = next((
            row for row in spending_rows if row.merchant and row.payment_method
        ), None)
    if combined_row:
        month = combined_row.date.strftime("%Y-%m")
        category = spending_category(combined_row)
        question = (
            f"How much did I spend at {combined_row.merchant} by {combined_row.payment_method} "
            f"for {category} in {month}?"
        )
        result = query_result(rows, {
            "operation": "total", "metric": "spending",
            "scope": {
                "merchant": combined_row.merchant,
                "payment_method": combined_row.payment_method,
                "category": category,
                "month": month,
            },
        })
        cases.append((question, [rupees(result["total_paise"])], "query_statement"))

    duplicate_result = query_result(rows, {
        "operation": "duplicates", "metric": "spending",
    })
    cases.append((
        "Were there any duplicate charges in this statement?",
        [duplicate_result["answer"].splitlines()[0]], "query_statement",
    ))

    cases.append((
        "What was the weather yesterday?",
        ["I can answer questions about the selected CSV"], "query_statement",
    ))
    unsupported_questions = (
        "What is my net worth?",
        "How much tax do I owe?",
        "What are my investments worth?",
        "How much will I spend next month?",
        "Can I afford a vacation?",
    )
    for question in unsupported_questions:
        reason = unsupported_transaction_request(question)
        assert reason is not None
        cases.append((question, [reason], "statement scope check"))

    count_answer = statement_profile_answer("How many transactions are recorded?", rows)
    cases.append((
        "How many transactions are recorded?", [count_answer], "statement profile",
    ))

    savings_question = "Did I save any money during November?"
    savings_answer = statement_profile_answer(savings_question.casefold(), rows)
    if savings_answer:
        cases.append((savings_question, [savings_answer], "statement profile"))

    project_dir = Path(__file__).resolve().parents[1]

    def run_question(question: str, fragments: list[str], expected_tool: str | None) -> str:
        completed = subprocess.run(
            [str(project_dir / "finsight"), str(statement.resolve()), "--ask", question],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=180,
        )
        output = completed.stdout
        if completed.returncode:
            raise AssertionError(completed.stderr.strip() or output.strip())
        assert "FinSight:" in output, output
        for fragment in fragments:
            assert fragment in output, f"Missing {fragment!r} from answer: {output}"
        if expected_tool:
            assert f"Tools used: {expected_tool}" in output, output
        return f"matched answer and route {expected_tool or 'profile'}"

    return [
        outcome("agent-e2e", question, lambda q=question, f=fragments, t=tool: run_question(q, f, t))
        for question, fragments, tool in cases
    ]


def check_generated_agent_cases(
    rows, seed: int = 4172026, count: int = 8, statement: Path | None = None,
) -> list[Result]:
    """Check live CLI answers for generated questions against the selected rows."""
    from tempfile import TemporaryDirectory

    project_dir = Path(__file__).resolve().parents[1]
    if statement is not None:
        return _run_generated_agent_cases(statement, rows, seed, count, project_dir)

    with TemporaryDirectory(prefix="finsight-generated-agent-") as folder:
        statement_path = Path(folder) / "generated_statement.csv"
        optional_fields = {
            "reference": "reference", "merchant": "merchant", "category": "category",
            "account_label": "account_label", "transaction_kind": "kind",
            "payment_method": "payment_method", "transaction_time": "transaction_time",
        }
        fields = (
            "date", "description", "amount", "type",
            *(field for field, attribute in optional_fields.items()
              if any(getattr(row, attribute) for row in rows)),
        )
        with statement_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                values = {
                    "date": row.date.isoformat(), "description": row.description,
                    "amount": f"{Decimal(row.amount_paise) / 100:.2f}",
                    "type": row.direction, "reference": row.reference,
                    "merchant": row.merchant, "category": row.category,
                    "account_label": row.account_label,
                    "transaction_kind": row.kind, "payment_method": row.payment_method,
                    "transaction_time": row.transaction_time,
                }
                writer.writerow({field: values[field] for field in fields})
        imported_rows = read_statement(statement_path)
        return _run_generated_agent_cases(statement_path, imported_rows, seed, count, project_dir)


def _run_generated_agent_cases(statement, rows, seed, count, project_dir) -> list[Result]:
    cases = generated_model_cases(rows, seed, max(count, 48))
    operations = ("total", "count", "average", "breakdown", "compare", "list", "largest", "duplicates")
    selected = []
    used = set()
    for operation in operations:
        for case in cases:
            if case["operation"] != operation or case["question"] in used:
                continue
            spec = _case_query(case)
            expected = query_result(rows, spec)
            if operation == "compare" and "amount_paise" not in expected:
                continue
            if operation == "breakdown" and not expected.get("groups"):
                continue
            if operation in {"list", "largest"} and "No matching transactions" in expected["answer"]:
                continue
            selected.append((case, expected))
            used.add(case["question"])
            break

    if count < len(selected):
        selected = selected[:count]
    answer_checks = [
        (case["question"], _answer_fragments(case, expected))
        for case, expected in selected
    ]

    if not any(row.transaction_time for row in rows):
        question = "At what time did I spend the most?"
        ranking = whole_statement_rank(question.casefold())
        expected = query_result(rows, ranking) if ranking else {"answer": ""}
        if "no recorded times" in expected["answer"].casefold():
            answer_checks.append((question, ["no recorded times", "transaction_time"]))

    if any(not row.payment_method for row in rows):
        question = "Which payment methods were used?"
        answer = statement_profile_answer(question.casefold(), rows)
        if answer and "no payment methods are recorded" in answer.casefold():
            answer_checks.append((question, [answer]))

    if any(not row.merchant for row in rows):
        question = "Which merchant appears most frequently?"
        answer = statement_profile_answer(question.casefold(), rows)
        if answer and "no merchant values" in answer.casefold():
            answer_checks.append((question, [answer]))

    categories = sorted({
        spending_category(row) for row in rows
        if row.direction == "debit" and spending_category(row).casefold() != "uncategorized"
    })
    if categories:
        missing_category = next(
            (candidate for candidate in ("Entertainment", "Travel", "Health")
             if candidate.casefold() not in {value.casefold() for value in categories}),
            None,
        )
        if missing_category:
            question = f"Am I spending more on {categories[0]} or {missing_category}?"
            answer = statement_profile_answer(question.casefold(), rows)
            if answer and "should i compare" in answer.casefold():
                answer_checks.append((question, [answer]))

    balance_question = "What is my current account balance?"
    balance_answer = statement_profile_answer(balance_question.casefold(), rows)
    if balance_answer:
        answer_checks.append((balance_question, [balance_answer]))

    missing_merchant = "Merchant-Not-In-Statement-84721"
    unknown_merchant_question = f"How much did I spend at {missing_merchant}?"
    unknown_merchant_query = ground_query(
        {"operation": "total", "metric": "spending", "scope": {"merchant": missing_merchant}},
        unknown_merchant_question.casefold(), unknown_merchant_question.casefold(),
        sorted({row.date.strftime("%Y-%m") for row in rows}),
        {"merchant": {row.merchant or row.description for row in rows if row.merchant or row.description}},
    )
    if unknown_merchant_query["operation"] == "clarify":
        answer_checks.append((unknown_merchant_question, ["no matching merchant", missing_merchant]))

    results = []
    for question, fragments in answer_checks:
        def run_question(question=question, fragments=fragments):
            completed = subprocess.run(
                [str(project_dir / "finsight"), str(statement.resolve()), "--ask", question],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=180,
            )
            output = completed.stdout
            if completed.returncode:
                raise AssertionError(completed.stderr.strip() or output.strip())
            assert "FinSight:" in output, output
            for fragment in fragments:
                assert fragment.casefold() in output.casefold(), f"Missing {fragment!r} from answer: {output}"
            return "; ".join(fragments)

        results.append(outcome("generated-agent-e2e", question, run_question))
    return results


def _case_query(case: dict[str, str]) -> StatementQuery:
    spec = {
        "operation": case["operation"], "metric": case["metric"],
        "scope": json.loads(case.get("scope_json") or "{}"),
        "group_by": case.get("group_by") or "category",
        "rank_direction": case.get("rank_direction") or "highest",
        "limit": 20 if case.get("limit") == "all" else int(case.get("limit") or "5"),
        "include_all_groups": (
            case.get("include_all_groups", "").casefold() == "true"
            or case["operation"] == "breakdown" and case.get("rank_direction") == "none"
        ),
    }
    if case.get("comparison_json"):
        spec["comparison"] = json.loads(case["comparison_json"])
    return StatementQuery.model_validate(spec)


def _answer_fragments(case: dict[str, str], expected: dict) -> list[str]:
    operation = case["operation"]
    if operation in {"total", "average"} and "total_paise" not in expected:
        return [expected["answer"].split(". ", 1)[0]]
    if operation == "average":
        amount = expected["answer"].rsplit(": ", 1)[-1].rstrip(".")
        return [amount]
    if operation == "total":
        return [rupees(expected["total_paise"])]
    if operation == "count":
        return [f"{expected['count']} matching transactions"]
    if operation == "compare":
        return [rupees(expected["amount_paise"]), rupees(expected["comparison_amount_paise"])]
    if operation == "breakdown":
        group = expected["groups"][0]
        return [group["label"], rupees(group["amount_paise"])]
    if operation in {"list", "largest"}:
        line = expected["answer"].splitlines()[1]
        return [line.split(" · ")[0].removeprefix("- "), line.split(" · ")[1].split()[0]]
    if operation == "duplicates":
        return [expected["answer"].splitlines()[0]]
    raise ValueError(f"No answer checks are defined for {operation}.")


def check_combined_filter_calculations(rows, cases: int = 32) -> list[Result]:
    """Cross-check sums and counts under generated combinations of CSV filters."""
    rng = Random(8042026)
    metrics = {
        "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
        "debits": lambda row: row.direction == "debit",
        "credits": lambda row: row.direction == "credit",
        "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
        "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
        "transactions": lambda row: True,
    }
    fields = (
        "category", "merchant", "payment_method", "account", "transaction_kind",
        "month", "date", "reference",
    )
    results = []
    for index in range(cases):
        metric = rng.choice(tuple(metrics))
        candidates = [row for row in rows if metrics[metric](row)]
        if not candidates:
            continue
        example = rng.choice(candidates)
        labels = {
            "category": spending_category(example),
            "merchant": example.merchant or example.description,
            "payment_method": example.payment_method,
            "account": example.account_label,
            "transaction_kind": example.kind,
            "month": example.date.strftime("%Y-%m"),
            "date": example.date.isoformat(),
            "reference": example.reference,
        }
        chosen_fields = rng.sample(fields, rng.randint(2, 5))
        if "month" in chosen_fields and "date" in chosen_fields:
            chosen_fields.remove(rng.choice(("month", "date")))
        chosen_fields = [field for field in chosen_fields if labels[field]]
        selected_filters = {field: labels[field] for field in chosen_fields}
        scope = {
            field: value for field, value in selected_filters.items() if field != "date"
        }
        if "date" in selected_filters:
            scope["start_date"] = selected_filters["date"]
            scope["end_date"] = selected_filters["date"]
        amount_filter = None
        if rng.choice((True, False)):
            amount_filter = {
                "operator": rng.choice(("gt", "gte", "lt", "lte", "eq")),
                "rupees": str(Decimal(example.amount_paise) / 100),
            }
            scope["amount"] = amount_filter

        expected_rows = []
        for row in rows:
            if not metrics[metric](row):
                continue
            row_values = {
                "category": spending_category(row),
                "merchant": row.merchant or row.description,
                "payment_method": row.payment_method,
                "account": row.account_label,
                "transaction_kind": row.kind,
                "month": row.date.strftime("%Y-%m"),
                "date": row.date.isoformat(),
                "reference": row.reference,
            }
            matches = True
            for field, value in selected_filters.items():
                if field == "merchant":
                    matches &= searchable_text(value) in searchable_text(row_values[field])
                else:
                    matches &= searchable_text(value) == searchable_text(row_values[field])
            if amount_filter:
                amount = Decimal(row.amount_paise)
                bound = Decimal(amount_filter["rupees"]) * 100
                predicate = {
                    "gt": amount > bound, "gte": amount >= bound,
                    "lt": amount < bound, "lte": amount <= bound, "eq": amount == bound,
                }[amount_filter["operator"]]
                matches &= predicate
            if matches:
                expected_rows.append(row)

        for operation in ("total", "count", "average"):
            if operation != "count" and metric == "transactions":
                continue

            def run(operation=operation, metric=metric, scope=scope, expected_rows=expected_rows):
                result = query_result(rows, {
                    "operation": operation, "metric": metric, "scope": scope,
                })
                expected_total = sum(row.amount_paise for row in expected_rows)
                if operation == "count":
                    assert result["count"] == len(expected_rows)
                elif not expected_rows:
                    assert result.get("count") == 0
                elif operation == "average":
                    average_paise = Decimal(expected_total) / len(expected_rows)
                    assert rupees(average_paise) in result["answer"]
                else:
                    assert result["total_paise"] == expected_total
                return result["answer"]

            results.append(outcome(f"combined:{metric}:{operation}", str(index + 1), run))
    return results


def check_all_filter_combinations(rows) -> list[Result]:
    """Check every subset of supported fields against independent row calculations."""
    fields = (
        "category", "merchant", "payment_method", "account", "transaction_kind",
        "description", "reference", "month", "date",
    )
    source_examples = [
        row for row in rows
        if row.merchant and row.payment_method and row.account_label
        and row.kind and row.reference and row.description
    ]
    if not source_examples:
        return []
    step = max(1, (len(source_examples) + 23) // 24)
    examples = source_examples[::step][:24]
    matrix_rows = examples
    row_labels = {
        id(row): {
            "category": spending_category(row),
            "merchant": row.merchant or row.description,
            "payment_method": row.payment_method,
            "account": row.account_label,
            "transaction_kind": row.kind,
            "description": row.description,
            "reference": row.reference,
            "month": row.date.strftime("%Y-%m"),
            "date": row.date.isoformat(),
        }
        for row in matrix_rows
    }

    metrics = {
        "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
        "debits": lambda row: row.direction == "debit",
        "credits": lambda row: row.direction == "credit",
        "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
        "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
        "net_spending": lambda row: (
            row.direction == "credit" and row.kind == "refund"
            or row.direction == "debit" and row.kind != "internal_transfer"
        ),
        "transactions": lambda row: True,
    }
    amount_operators = {
        "gt": lambda value, bound: value > bound,
        "gte": lambda value, bound: value >= bound,
        "lt": lambda value, bound: value < bound,
        "lte": lambda value, bound: value <= bound,
        "eq": lambda value, bound: value == bound,
    }
    subsets = []
    for size in range(len(fields) + 1):
        for selected_fields in combinations(fields, size):
            if "month" in selected_fields and "date" in selected_fields:
                continue
            subsets.append(selected_fields)

    def run():
        checks = 0
        for index, selected_fields in enumerate(subsets):
            example = examples[(index * 37) % len(examples)]
            values = {
                "category": spending_category(example),
                "merchant": example.merchant,
                "payment_method": example.payment_method,
                "account": example.account_label,
                "transaction_kind": example.kind,
                "description": example.description,
                "reference": example.reference,
                "month": example.date.strftime("%Y-%m"),
                "date": example.date.isoformat(),
            }
            scope = {}
            for field in selected_fields:
                if field == "date":
                    scope["start_date"] = values[field]
                    scope["end_date"] = values[field]
                else:
                    scope[field] = values[field]

            def matching_rows(amount_filter=None, amount_range=None):
                selected = []
                for row in matrix_rows:
                    row_values = row_labels[id(row)]
                    matches = True
                    for field in selected_fields:
                        expected = values[field]
                        actual = row_values[field]
                        if field in {"merchant", "description"}:
                            matches &= searchable_text(expected) in searchable_text(actual)
                        else:
                            matches &= searchable_text(expected) == searchable_text(actual)
                    amount_paise = Decimal(row.amount_paise)
                    if amount_filter:
                        bound = Decimal(amount_filter["rupees"]) * 100
                        matches &= amount_operators[amount_filter["operator"]](amount_paise, bound)
                    if amount_range:
                        lower = amount_range.get("minimum_rupees")
                        upper = amount_range.get("maximum_rupees")
                        if lower is not None:
                            matches &= amount_paise >= Decimal(lower) * 100
                        if upper is not None:
                            matches &= amount_paise <= Decimal(upper) * 100
                    if matches:
                        selected.append(row)
                return selected

            for metric, predicate in metrics.items():
                valid_operations = ("count",) if metric == "transactions" else ("total", "count")
                expected_rows = [row for row in matching_rows() if predicate(row)]
                expected_count = len(expected_rows)
                expected_total = sum(
                    -row.amount_paise if metric == "net_spending" and row.direction == "credit"
                    else row.amount_paise
                    for row in expected_rows
                )
                for operation in valid_operations:
                    result = query_result(matrix_rows, {
                        "operation": operation, "metric": metric, "scope": scope,
                    })
                    if operation == "count":
                        assert result["count"] == expected_count, (selected_fields, metric, result, expected_count)
                    elif expected_count:
                        assert result["total_paise"] == expected_total, (
                            selected_fields, metric, result, expected_total,
                        )
                    else:
                        assert result["count"] == 0, (selected_fields, metric, result)
                    checks += 1

            threshold = {"operator": "eq", "rupees": str(Decimal(example.amount_paise) / 100)}
            for operator_name in amount_operators:
                amount_filter = {**threshold, "operator": operator_name}
                expected_rows = [
                    row for row in matching_rows(amount_filter=amount_filter)
                    if row.direction == "debit"
                ]
                result = query_result(matrix_rows, {
                    "operation": "count", "metric": "debits",
                    "scope": {**scope, "amount": amount_filter},
                })
                assert result["count"] == len(expected_rows), (
                    selected_fields, amount_filter, result, len(expected_rows),
                )
                checks += 1

            amount_range = {
                "minimum_rupees": str(Decimal(example.amount_paise) / 100),
                "maximum_rupees": str(Decimal(example.amount_paise) / 100),
            }
            expected_rows = [
                row for row in matching_rows(amount_range=amount_range)
                if row.direction == "debit" and row.kind != "internal_transfer"
            ]
            result = query_result(matrix_rows, {
                "operation": "count", "metric": "spending",
                "scope": {**scope, "amount_range": amount_range},
            })
            assert result["count"] == len(expected_rows), (
                selected_fields, amount_range, result, len(expected_rows),
            )
            checks += 1
        return f"{len(subsets)} filter subsets · {checks} metric and amount checks"

    return [outcome("filter-matrix", "all supported filter subsets", run)]


def check_date_range_language(rows) -> list[Result]:
    ordered_dates = sorted({row.date.isoformat() for row in rows})
    if len(ordered_dates) <= 3:
        return []
    months = sorted({row.date.strftime("%Y-%m") for row in rows})
    start, end = ordered_dates[1], ordered_dates[-2]
    questions = (
        (f"How much did I spend from {start} to {end}?", "gross_spending", "spending"),
        (f"Total debits between {start} and {end}", "raw_debits", "debits"),
        (f"What were my expenses from {start} through {end}?", "gross_spending", "spending"),
    )
    results = []
    for question, total_metric, query_metric in questions:
        def run(question=question, total_metric=total_metric, query_metric=query_metric, start=start, end=end):
            arguments = total_arguments(question.casefold().rstrip("?!.,"), months)
            assert arguments is not None
            assert arguments["metric"] == total_metric
            assert arguments["start_date"] == start and arguments["end_date"] == end
            result = query_result(rows, {
                "operation": "total", "metric": query_metric,
                "scope": {"start_date": start, "end_date": end},
            })
            expected = sum(
                row.amount_paise for row in rows
                if row.direction == "debit"
                and (query_metric == "debits" or row.kind != "internal_transfer")
                and start <= row.date.isoformat() <= end
            )
            assert result["total_paise"] == expected
            return result["answer"]
        results.append(outcome("date-range-language", question, run))
    invalid_ranges = (
        ("How much did I spend from 2024-02-31 to 2024-03-01?", "valid dates"),
        ("How much did I spend from 2024-03-01 to 2024-02-28?", "on or before"),
    )
    for question, expected_error in invalid_ranges:
        def run(question=question, expected_error=expected_error):
            try:
                total_arguments(question.casefold().rstrip("?!.,"), months)
            except PeriodError as error:
                assert expected_error in str(error)
                return str(error)
            raise AssertionError("An invalid date range was not rejected")
        results.append(outcome("invalid-date-range", question, run))
    return results


def check_question_grounding(rows) -> list[Result]:
    months = sorted({row.date.strftime("%Y-%m") for row in rows})
    results = []
    results.extend(check_date_range_language(rows))
    available_values = {
        "category": {spending_category(row) for row in rows},
        "merchant": {row.merchant or row.description for row in rows},
        "payment_method": {row.payment_method for row in rows if row.payment_method},
        "account": {row.account_label for row in rows if row.account_label},
        "transaction_kind": {row.kind for row in rows if row.kind},
        "reference": {row.reference for row in rows if row.reference},
    }
    comparison_question = "Compare grocery spending in January and February 2024"
    def filtered_comparison_route():
        inventory = {
            "category": sorted({spending_category(row) for row in rows}),
            "merchant": sorted({row.merchant or row.description for row in rows}),
        }
        assert comparison_arguments(comparison_question, months, inventory) is None
        assert comparison_arguments("Compare spending in January and February 2024", months, inventory)
        plan = {
            "operation": "compare", "metric": "spending",
            "scope": {"category": "Groceries", "month": "2024-02"},
            "comparison": {"month": "2024-02"},
        }
        grounded = ground_query(plan, comparison_question, comparison_question, months, available_values)
        assert grounded["scope"].get("category") == "Groceries"
        assert grounded["scope"].get("month") == "2024-01"
        assert grounded["comparison"].get("month") == "2024-02"
        return "Named category retained; month order follows the question"
    results.append(outcome("filtered-comparison", comparison_question, filtered_comparison_route))

    def avoid_merchant_as_category():
        question = "How much did I spend at Grocery Kingdom?"
        plan = {
            "operation": "total", "metric": "spending",
            "scope": {"merchant": "Grocery Kingdom"},
        }
        available = {
            "category": {"Groceries"},
            "merchant": {"Grocery Kingdom"},
        }
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available)
        assert grounded["scope"].get("merchant") == "Grocery Kingdom"
        assert "category" not in grounded["scope"]
        return str(grounded["scope"])
    results.append(outcome("filter-disambiguation", "merchant name overlaps a category", avoid_merchant_as_category))

    def ambiguous_merchant_filter():
        question = "How much did I spend at Market?"
        available = {
            "merchant": {"Market One", "Market Plus"},
        }
        plan = {
            "operation": "total", "metric": "spending",
            "scope": {"merchant": "Market"},
        }
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available)
        assert grounded["operation"] == "clarify"
        assert "Market One" in grounded["clarification"]
        assert "Market Plus" in grounded["clarification"]
        return grounded["clarification"]
    results.append(outcome("ambiguous-filter", "merchant prefix matches two values", ambiguous_merchant_filter))

    def clarify_two_group_fields():
        question = "Show spending grouped by both merchant and category"
        plan = {
            "operation": "breakdown", "metric": "spending",
            "group_by": "merchant", "scope": {},
        }
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available_values)
        assert grounded["operation"] == "clarify"
        assert "merchant" in grounded["clarification"]
        assert "category" in grounded["clarification"]
        return grounded["clarification"]
    results.append(outcome("unsupported-grouping", "merchant and category", clarify_two_group_fields))

    month_phrases = {
        month: (date.fromisoformat(f"{month}-01").strftime("%B %Y"), date.fromisoformat(f"{month}-01").strftime("%B"))
        for month in months
    }
    for month, (long, short) in month_phrases.items():
        for phrase in (long, short, month):
            question = f"What were my total debits in {phrase}?".casefold()
            def run(question=question, month=month):
                proposed = {"operation": "total", "metric": "spending", "scope": {}}
                args = ground_query(proposed, question, question, months, available_values)
                result = query_result(rows, args)
                expected = sum(row.amount_paise for row in rows if row.direction == "debit" and row.date.strftime("%Y-%m") == month)
                assert result.get("total_paise") == expected
                return result["answer"]
            results.append(outcome("month-language", phrase, run))

    metric_phrases = {
        "spending": ("spending", "expenses", "money spent"),
        "debits": ("debits", "money out", "payments out"),
        "credits": ("credits", "money received", "money in"),
        "income": ("income", "salary", "earnings"),
        "refunds": ("refunds", "refund credits", "money refunded"),
    }
    for month in months:
        month_date = date.fromisoformat(f"{month}-01")
        month_forms = (month, month_date.strftime("%B %Y"), month_date.strftime("%B"))
        for metric, phrases in metric_phrases.items():
            for metric_phrase in phrases:
                for month_phrase in month_forms:
                    question = f"How much {metric_phrase} in {month_phrase}?".casefold()
                    def run(question=question, month=month, metric=metric):
                        plan = {"operation": "total", "metric": "spending", "scope": {}}
                        args = ground_query(plan, question, question, months, available_values)
                        result = query_result(rows, args)
                        predicates = {
                            "spending": lambda row: row.direction == "debit" and row.kind != "internal_transfer",
                            "debits": lambda row: row.direction == "debit",
                            "credits": lambda row: row.direction == "credit",
                            "income": lambda row: row.direction == "credit" and is_income_kind(row.kind),
                            "refunds": lambda row: row.direction == "credit" and row.kind == "refund",
                        }
                        expected = sum(
                            row.amount_paise for row in rows
                            if predicates[metric](row) and row.date.strftime("%Y-%m") == month
                        )
                        assert args["metric"] == metric
                        assert args["scope"].get("month") == month
                        if expected:
                            assert result.get("total_paise") == expected
                        else:
                            assert result.get("count") == 0
                        return result["answer"]
                    results.append(outcome("metric-period-generated", question, run))

    paraphrases = [
        ("what was my total spend", "total", "spending"),
        ("how much did i pay out", "total", "debits"),
        ("how much money came in", "total", "credits"),
        ("how many outgoing transactions", "count", "debits"),
        ("show my biggest debit", "largest", "debits"),
    ]
    for phrase, operation, metric in paraphrases:
        def run(phrase=phrase, operation=operation, metric=metric):
            plan = {"operation": operation, "metric": metric, "scope": {}, "limit": 1}
            args = ground_query(plan, phrase, phrase, months, available_values)
            result = query_result(rows, args)
            assert result["answer"] and "No matching transactions" not in result["answer"]
            return result["answer"]
        results.append(outcome("intent-grounding", phrase, run))

    limit_phrases = (
        ("show three largest debit transactions", "largest", 3),
        ("show 3 biggest debit transactions", "largest", 3),
        ("largest four debit transactions", "largest", 4),
        ("show top three debit transactions", "largest", 3),
        ("list the ten latest transactions", "list", 10),
        ("show 2 transactions", "list", 2),
        ("show 26 largest debit transactions", "largest", 20),
    )
    for phrase, operation, expected_limit in limit_phrases:
        def run(phrase=phrase, operation=operation, expected_limit=expected_limit):
            plan = {"operation": operation, "metric": "debits", "scope": {}, "limit": 1}
            args = ground_query(plan, phrase, phrase, months, available_values)
            assert args["limit"] == expected_limit, args
            return f"limit={args['limit']}"
        results.append(outcome("requested-limit", phrase, run))

    for direction in ("highest", "lowest"):
        for group in ("date", "month", "weekday", "hour"):
            question = f"When did I spend the {direction} by {group}?"
            def run(question=question, direction=direction, group=group):
                args = whole_statement_rank(question.casefold())
                assert args is not None
                assert args["rank_direction"] == direction
                assert args["group_by"] == group
                return query_result(rows, args)["answer"]
            results.append(outcome("natural-ranking", question, run))

    verbs = ("spend", "spending", "spent", "expenses")
    ranks = ("highest", "most", "least", "lowest")
    groups = ("day", "date", "month", "hour", "time", "weekday")
    forms = (
        "which {group} did i {verb} the {rank}",
        "on which {group} did i {verb} the {rank}",
        "when did i {verb} the {rank} by {group}",
        "what was my {rank} {verb} {group}",
    )
    group_names = {"day": "date", "date": "date", "month": "month", "hour": "hour", "time": "hour", "weekday": "weekday"}
    for verb in verbs:
        for direction in ranks:
            for group in groups:
                for form in forms:
                    question = form.format(group=group, verb=verb, rank=direction)
                    def run(question=question, direction=direction, group=group):
                        args = whole_statement_rank(question)
                        assert args is not None
                        expected_direction = "lowest" if direction in {"least", "lowest"} else "highest"
                        assert args["rank_direction"] == expected_direction
                        assert args["group_by"] == group_names[group]
                        assert query_result(rows, args)["groups"]
                        return str(args)
                    results.append(outcome("ranking-language-generated", question, run))

    for pair in (("debits", "October", "November"), ("credits", "January", "February")):
        metric, first, second = pair
        question = f"How did {metric} change from {first} to {second}?".casefold()
        def run(question=question):
            args = comparison_arguments(question, months)
            if args is None:
                return "clarify/unsupported (expected for absent or ambiguous month)"
            return query_result(rows, args)["answer"]
        results.append(outcome("comparison-language", question, run))

    for phrase in (
        "what about in february",
        "how much did I spend between 2025-13-01 and 2025-13-31",
        "show my total spending in an unknown category",
        "what was the weather in november",
    ):
        def run(phrase=phrase):
            plan = {"operation": "unsupported", "metric": "spending", "scope": {}}
            args = ground_query(plan, phrase.casefold(), phrase.casefold(), months, available_values)
            if args["operation"] == "unsupported":
                return "unsupported request explicitly identified"
            if args["operation"] == "clarify":
                return args["clarification"]
            raise AssertionError(f"Unrelated or unclear question was not rejected: {args}")
        results.append(outcome("adversarial", phrase, run))

    for field, value in (("category", "Rent"), ("merchant", "Unlisted Store"), ("payment_method", "crypto")):
        question = f"How much did I spend on {value}?".casefold()
        def run(field=field, value=value, question=question):
            plan = {"operation": "total", "metric": "spending", "scope": {field: value}}
            args = ground_query(plan, question, question, months, available_values)
            assert args["operation"] == "clarify", args
            assert value.casefold() in args["clarification"].casefold()
            return args["clarification"]
        results.append(outcome("unknown-filter", f"{field}={value}", run))

    def unknown_month():
        plan = {"operation": "total", "metric": "spending", "scope": {}}
        year = max(int(month[:4]) for month in months) + 1
        args = ground_query(plan, f"spending in January {year}", f"spending in January {year}", months, available_values)
        assert args["scope"].get("month") == f"{year}-01"
        result = query_result(rows, args)
        assert "No matching transactions" in result["answer"]
        return result["answer"]
    results.append(outcome("missing-period", "unavailable month", unknown_month))

    metric_intents = (
        ("How much money went out in December 2024?", "total", "debits"),
        ("How much money came in during March 2024?", "total", "credits"),
        ("What was the total amount received in March 2024?", "total", "credits"),
        ("How many income transactions are there in April 2024?", "count", "income"),
        ("How many incoming transactions were recorded in January 2024?", "count", "credits"),
    )
    for question, operation, metric in metric_intents:
        def run(question=question, operation=operation, metric=metric):
            text = question.casefold()
            plan = {"operation": "total", "metric": "spending", "scope": {}}
            grounded = ground_query(plan, text, text, months, available_values)
            assert grounded["operation"] == operation
            assert grounded["metric"] == metric
            return f"{grounded['operation']} {grounded['metric']}"
        results.append(outcome("metric-intent-grounding", question, run))

    def remove_redundant_refund_filter():
        question = "How much was refunded in January 2024?"
        plan = {
            "operation": "total", "metric": "refunds",
            "scope": {"month": "2024-01", "transaction_kind": "refund"},
        }
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available_values)
        assert grounded["metric"] == "refunds"
        assert "transaction_kind" not in grounded["scope"]
        return str(grounded["scope"])
    results.append(outcome("redundant-filter", "refund metric", remove_redundant_refund_filter))

    cutoff_phrases = (
        ("over ₹100.00", "gt"),
        ("more than INR 100.00", "gt"),
        ("greater than ₹100.00", "gt"),
        ("at least ₹100.00", "gte"),
        ("no less than ₹100.00", "gte"),
        ("at or above ₹100.00", "gte"),
        ("under ₹100.00", "lt"),
        ("less than ₹100.00", "lt"),
        ("at most ₹100.00", "lte"),
        ("no more than ₹100.00", "lte"),
        ("at or below ₹100.00", "lte"),
    )
    for phrase, expected_operator in cutoff_phrases:
        question = f"How many debit transactions were {phrase}?"
        def run(question=question, expected_operator=expected_operator):
            plan = {"operation": "count", "metric": "debits", "scope": {}}
            grounded = ground_query(plan, question.casefold(), question.casefold(), months, available_values)
            amount = grounded["scope"].get("amount", {})
            assert amount.get("operator") == expected_operator
            assert Decimal(str(amount.get("rupees"))) == Decimal("100.00")
            return str(amount)
        results.append(outcome("amount-wording", phrase, run))

    def amount_range_grounding():
        question = "How many transactions cost between ₹100.00 and ₹500.00?"
        plan = {"operation": "count", "metric": "transactions", "scope": {}}
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available_values)
        assert grounded["scope"].get("amount_range") == {
            "minimum_rupees": "100.00", "maximum_rupees": "500.00",
        }
        return str(grounded["scope"]["amount_range"])
    results.append(outcome("amount-range", "inclusive rupee bounds", amount_range_grounding))

    def amount_filtered_comparison():
        def comparison_plan():
            return {"operation": "compare", "metric": "debits", "scope": {}, "comparison": {}}

        range_question = "Compare debit spending for transactions between ₹100 and ₹500 in January and February 2024"
        assert comparison_arguments(range_question.casefold(), months) is None
        ranged = ground_query(comparison_plan(), range_question.casefold(), range_question.casefold(), months, available_values)
        assert ranged["operation"] == "compare"
        assert ranged["scope"].get("amount_range") == {
            "minimum_rupees": "100", "maximum_rupees": "500",
        }
        assert ranged["scope"].get("month") == "2024-01"
        assert ranged["comparison"].get("month") == "2024-02"

        cutoff_question = "Compare debit spending over ₹100 in January and February 2024"
        assert comparison_arguments(cutoff_question.casefold(), months) is None
        cutoff = ground_query(comparison_plan(), cutoff_question.casefold(), cutoff_question.casefold(), months, available_values)
        assert cutoff["scope"].get("amount") == {"operator": "gt", "rupees": "100"}
        assert cutoff["comparison"].get("month") == "2024-02"
        return str(ranged["scope"])
    results.append(outcome("amount-range-comparison", "shared inclusive bounds", amount_filtered_comparison))

    def reversed_amount_range():
        question = "How many transactions cost between ₹500 and ₹100?"
        plan = {"operation": "count", "metric": "transactions", "scope": {}}
        grounded = ground_query(plan, question.casefold(), question.casefold(), months, available_values)
        assert grounded["operation"] == "clarify"
        assert "lower amount is greater" in grounded["clarification"]
        return grounded["clarification"]
    results.append(outcome("invalid-amount-range", "lower bound exceeds upper bound", reversed_amount_range))
    return results


def check_weekly_question_variants(rows) -> list[Result]:
    """Check weekly phrasings against an independently grouped year total."""
    from collections import Counter

    year = str(min(row.date.year for row in rows))
    questions = (
        f"How much did I spend each week in {year}?",
        f"Show my spending every week during {year}.",
        f"Give me a weekly spending breakdown for {year}.",
        f"Break down expenses by week in {year}.",
        f"What were my expenses per week in {year}?",
    )
    expected = Counter()
    for row in rows:
        if row.date.year == int(year) and row.direction == "debit" and row.kind != "internal_transfer":
            iso = row.date.isocalendar()
            expected[f"{iso.year}-W{iso.week:02d}"] += row.amount_paise

    results = []
    for question in questions:
        def matches(question=question):
            arguments = ground_query(
                {"operation": "total", "metric": "spending", "scope": {}},
                question.casefold(), question.casefold(),
            )
            assert arguments["operation"] == "breakdown", arguments
            assert arguments["group_by"] == "week", arguments
            assert arguments["scope"]["start_date"] == f"{year}-01-01", arguments
            assert arguments["scope"]["end_date"] == f"{year}-12-31", arguments
            result = query_result(rows, arguments)
            actual = {group["label"]: group["amount_paise"] for group in result["groups"]}
            assert actual == dict(expected), (actual, dict(expected))
            return f"{len(actual)} ISO-week totals match independent grouping"

        results.append(outcome("weekly-grounding", question, matches))
    return results


def check_import_edge_cases() -> list[Result]:
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from src.transactions import StatementError, read_statement

    cases = {
        "four required columns only": (
            "date,description,amount,type\n2026-11-20,Unlisted purchase,12.34,debit\n", 1
        ),
        "alternate headers and split amounts": (
            "Transaction Date,Narration,Debit,Credit,Reference Number,Category\n"
            "13/11/2026,Market,0,1500,IN1,Income\n14/11/2026,Shop,450,0,OUT1,Shopping\n", 2
        ),
        "signed amounts without a direction column": (
            "Posting Date,Particulars,Signed Amount\n"
            "2026-11-01,Salary,1500\n2026-11-02,Shop,-450\n", 2
        ),
        "amount without a direction or signed header": (
            "date,description,amount\n2026-11-01,unclear,10\n", None
        ),
        "unsigned amount without a direction column": (
            "date,description,amount\n2026-11-01,unclear,10\n", None
        ),
        "both debit and credit populated": (
            "date,description,debit,credit\n2026-11-01,ambiguous,1,2\n", None
        ),
        "unknown header": ("date,description,amount,type,foo\n2026-11-01,x,1,debit,y\n", None),
        "bad date": ("date,description,amount,type\n31/31/2026,x,1,debit\n", None),
        "ambiguous date": ("date,description,amount,type\n01/02/2026,x,1,debit\n", None),
        "unsupported currency": ("date,description,amount,type,currency\n2026-11-01,x,1,debit,USD\n", None),
    }
    results = []
    with TemporaryDirectory() as folder:
        for name, (content, expected_count) in cases.items():
            def run(name=name, content=content, expected_count=expected_count):
                path = Path(folder) / f"{name}.csv"
                path.write_text(content, encoding="utf-8")
                try:
                    rows = read_statement(path)
                except StatementError:
                    assert expected_count is None
                    return "rejected safely"
                assert expected_count is not None and len(rows) == expected_count
                return f"accepted {len(rows)} rows"
            results.append(outcome("import-edge", name, run))
    def run_date_formats():
        assert parse_date("13/11/2026") == date(2026, 11, 13)
        assert parse_date("11/13/2026") == date(2026, 11, 13)
        try:
            parse_date("01/02/2026")
        except ValueError as error:
            assert "ambiguous" in str(error)
        else:
            raise AssertionError("Ambiguous numeric dates must be rejected")
        return "Unambiguous dates parsed; ambiguous numeric date rejected"
    results.append(outcome("date-format", "day-first, month-first, ambiguous", run_date_formats))

    def run_aliases_through_queries():
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bank_export.csv"
            path.write_text(
                "Transaction Date,Narration,Debit,Credit,Reference Number,Category\n"
                "13/11/2026,Salary,0,1500,IN1,Income\n"
                "14/11/2026,Book Shop,450,0,OUT1,Shopping\n",
                encoding="utf-8",
            )
            rows = read_statement(path)
        spending = query_result(rows, {"operation": "total", "metric": "spending"})
        credits = query_result(rows, {"operation": "total", "metric": "credits"})
        assert spending["total_paise"] == 45000
        assert credits["total_paise"] == 150000
        return f"spending={spending['total_paise']} paise, credits={credits['total_paise']} paise"

    results.append(outcome("import-to-query", "alternate bank headers and split amounts", run_aliases_through_queries))

    def run_minimal_schema():
        with TemporaryDirectory() as folder:
            path = Path(folder) / "minimal.csv"
            path.write_text(
                "date,description,amount,type\n"
                "2026-11-20,Unlisted purchase,12.34,debit\n",
                encoding="utf-8",
            )
            rows = read_statement(path)
        assert len(rows) == 1
        assert not rows[0].merchant and not rows[0].payment_method
        total = query_result(rows, {"operation": "total", "metric": "spending"})
        breakdown = query_result(rows, {
            "operation": "breakdown", "metric": "spending", "group_by": "category",
        })
        assert total["total_paise"] == 1234
        assert breakdown["groups"] == [{"label": "Uncategorized", "amount_paise": 1234}]
        return "one minimal row totals ₹12.34 and remains uncategorized"

    results.append(outcome("minimal-schema", "four required columns", run_minimal_schema))
    return results


def check_sample_category_uncertainty() -> list[Result]:
    sample_path = Path(__file__).resolve().parents[1] / "Dataset" / "sample_transactions.csv"
    rows = read_statement(sample_path)
    question = "Compare grocery spending in September and October 2026"

    def run():
        result = query_result(rows, {
            "operation": "compare", "metric": "spending",
            "scope": {"month": "2026-09", "category": "Groceries"},
            "comparison": {"month": "2026-10"},
        })
        answer = result["answer"].casefold()
        assert "uncategorized debit totaling ₹1,250.50" in answer
        assert "cannot confirm whether they belong" in answer
        assert "couldn’t compare" in answer
        return result["answer"]

    return [outcome("sample-category-uncertainty", question, run)]


def check_custom_transaction_labels() -> list[Result]:
    from tempfile import TemporaryDirectory

    question = "How much did I spend by ACH for installment payments?"

    def run():
        with TemporaryDirectory() as folder:
            path = Path(folder) / "custom_labels.csv"
            path.write_text(
                "date,description,amount,type,payment_method,transaction_kind\n"
                "2026-12-01,Monthly plan,1200.00,debit,ACH,Installment Payment\n",
                encoding="utf-8",
            )
            rows = read_statement(path)
        available_values = {
            "category": {spending_category(row) for row in rows},
            "merchant": {row.merchant for row in rows if row.merchant},
            "payment_method": {row.payment_method for row in rows if row.payment_method},
            "account": {row.account_label for row in rows if row.account_label},
            "transaction_kind": {row.kind for row in rows if row.kind},
            "reference": {row.reference for row in rows if row.reference},
        }
        plan = {
            "operation": "total", "metric": "spending",
            "scope": {"transaction_kind": "Installment Payment"},
        }
        grounded = ground_query(plan, question.casefold(), question.casefold(), ["2026-12"], available_values)
        assert grounded["scope"].get("payment_method") == "ach"
        assert grounded["scope"].get("transaction_kind") == "installment payment"
        result = query_result(rows, grounded)
        assert result["total_paise"] == 120000
        assert "₹1,200.00" in result["answer"]
        return result["answer"]

    return [outcome("custom-labels", question, run)]


def check_high_cardinality_inventory(cases: int = 20) -> list[Result]:
    from tempfile import TemporaryDirectory

    from src.agent.graph import statement_value_inventory

    with TemporaryDirectory() as folder:
        path = Path(folder) / "many_labels.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow([
                "date", "description", "amount", "type", "merchant", "category",
                "payment_method", "account_label", "transaction_kind",
            ])
            for index in range(60):
                month = index % 12 + 1
                day = index % 28 + 1
                writer.writerow([
                    f"2026-{month:02d}-{day:02d}", f"Purchase {index:02d}",
                    f"{index + 1}.00", "debit", f"Merchant {index:02d}",
                    f"Category {index:02d}", f"Channel {index:02d}",
                    f"Account {index:02d}", "purchase",
                ])
        rows = read_statement(path)

    inventory = statement_value_inventory(rows)
    assert len(inventory["merchant"]) == 60
    assert "Merchant 59" not in inventory["merchant"][:40]
    available_values = {
        "category": {spending_category(row) for row in rows},
        "merchant": {row.merchant or row.description for row in rows},
        "payment_method": {row.payment_method for row in rows if row.payment_method},
        "account": {row.account_label for row in rows if row.account_label},
        "transaction_kind": {row.kind for row in rows if row.kind},
        "reference": {row.reference for row in rows if row.reference},
    }
    available_months = sorted({row.date.strftime("%Y-%m") for row in rows})
    results = []
    for index in range(60 - cases, 60):
        merchant = f"Merchant {index:02d}"
        category = f"Category {index:02d}"
        method = f"Channel {index:02d}"
        question = f"How much did I spend at {merchant} by {method} for {category}?"

        def run(index=index, merchant=merchant, category=category, method=method, question=question):
            plan = {"operation": "total", "metric": "spending", "scope": {}}
            grounded = ground_query(plan, question.casefold(), question.casefold(), available_months, available_values)
            assert grounded["scope"].get("merchant") == merchant
            assert grounded["scope"].get("payment_method") == method.casefold()
            assert grounded["scope"].get("category") == category
            result = query_result(rows, grounded)
            assert result["total_paise"] == (index + 1) * 100
            assert result["count"] == 1
            return result["answer"]

        results.append(outcome("large-inventory", f"merchant {index:02d}", run))
    return results


def check_follow_up_grounding() -> list[Result]:
    question = "What about ACH?"
    context = "How much did I spend at Market One over ₹50 in November 2026?"

    def run():
        plan = {
            "operation": "total", "metric": "spending",
            "scope": {
                "month": "2026-11", "merchant": "Market One",
                "payment_method": "ach", "amount": {"operator": "gt", "rupees": "50"},
            },
        }
        available_values = {
            "merchant": {"Market One"}, "payment_method": {"ach"},
        }
        grounded = ground_query(plan, question.casefold(), context.casefold(), ["2026-11"], available_values)
        assert grounded["scope"].get("month") == "2026-11"
        assert grounded["scope"].get("merchant") == "Market One"
        assert grounded["scope"].get("payment_method") == "ach"
        assert grounded["scope"].get("amount") == {"operator": "gt", "rupees": "50"}
        return str(grounded["scope"])

    return [outcome("follow-up-grounding", question, run)]


def check_model_cases(path: Path, rows) -> list[Result]:
    """Score actual model plans against human-labeled intent cases, when supplied."""
    import asyncio
    import json

    from langchain_core.messages import HumanMessage, SystemMessage

    from src.agent.graph import connect_ollama, recover_query_plan
    from src.agent.statement_profile import statement_profile_answer
    from src.agent.query_engine import StatementQuery
    from src.prompts import QUERY_PROMPT

    async def collect():
        model = await connect_ollama()
        planner = model.with_structured_output(StatementQuery, method="json_schema", include_raw=True)
        records = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
        available_months = sorted({row.date.strftime("%Y-%m") for row in rows})
        inventory = {
            "category": sorted({spending_category(row) for row in rows}, key=str.casefold),
            "merchant": sorted({row.merchant or row.description for row in rows}, key=str.casefold),
            "payment_method": sorted({row.payment_method for row in rows if row.payment_method}, key=str.casefold),
            "account": sorted({row.account_label for row in rows if row.account_label}, key=str.casefold),
            "transaction_kind": sorted({row.kind for row in rows if row.kind}, key=str.casefold),
        }
        data_context = "\n".join(f"Available {key} values: {', '.join(values[:40]) or 'none'}." for key, values in inventory.items())
        results = []
        for index, case in enumerate(records, 1):
            question = " ".join(case["question"].casefold().split()).rstrip("?!.,")
            expected = {
                "operation": case["operation"], "metric": case["metric"],
                "scope": json.loads(case.get("scope_json") or "{}"),
                "group_by": case.get("group_by") or "category",
                "rank_direction": case.get("rank_direction") or "highest",
                "limit": None if case.get("limit") == "all" else int(case.get("limit") or "5"),
                "include_all_groups": (
                    case.get("include_all_groups", "").casefold() == "true"
                    or case["operation"] == "breakdown" and case.get("rank_direction") == "none"
                ),
            }
            if case.get("comparison_json"):
                expected["comparison"] = json.loads(case["comparison_json"])

            # Bypass the model only when the deterministic production plan exactly matches the label.
            direct_plan = whole_statement_rank(question)
            if direct_plan is not None and all(
                direct_plan.get(field, {}) == expected.get(field, {})
                for field in ("operation", "metric", "scope", "group_by", "rank_direction", "limit")
            ):
                results.append(Result("model-plan", case["question"], True, "production uses matching deterministic ranking route"))
                continue
            direct_comparison = comparison_arguments(question, available_months, inventory)
            if direct_comparison is not None and all(
                direct_comparison.get(field, {}) == expected.get(field, {})
                for field in ("operation", "metric", "scope", "comparison")
            ):
                results.append(Result("model-plan", case["question"], True, "production uses matching deterministic comparison route"))
                continue
            direct_total = total_arguments(question, available_months)
            direct_metrics = {
                "gross_spending": "spending", "raw_debits": "debits", "raw_credits": "credits",
            }
            if direct_total is not None:
                direct_spec = {
                    "operation": "total",
                    "metric": direct_metrics.get(direct_total["metric"], direct_total["metric"]),
                    "scope": {key: direct_total[key] for key in ("month", "start_date", "end_date") if key in direct_total},
                }
                if all(direct_spec.get(field, {}) == expected.get(field, {}) for field in ("operation", "metric", "scope")):
                    results.append(Result("model-plan", case["question"], True, "production uses matching deterministic total route"))
                    continue
            profile_answer = statement_profile_answer(question, rows)
            if profile_answer is not None and case.get("operation") in {"metadata", "unsupported"}:
                results.append(Result("model-plan", case["question"], True, "production uses deterministic statement-profile route"))
                continue
            prompt = SystemMessage(content=(
                f"{QUERY_PROMPT}\nAvailable statement months: {', '.join(available_months)}.\n"
                "Use only observed values for dataset filters; clarify when a requested value is absent.\n"
                f"{data_context}"
            ))
            try:
                planned = await planner.ainvoke([prompt, HumanMessage(content=case["question"])])
                actual = planned.get("parsed")
                if actual is None:
                    actual = recover_query_plan(
                        planned,
                        case["question"].casefold(),
                        case["question"].casefold(),
                        available_months,
                        {field: set(labels) for field, labels in inventory.items()},
                    )
                    if actual is None:
                        error = planned.get("parsing_error")
                        detail = "Model returned no safe structured query"
                        if error is not None:
                            detail += f" ({type(error).__name__})"
                        results.append(Result("model-plan", case["question"], False, detail))
                        continue
                context = case["question"].casefold()
                available_values = {
                    "category": {spending_category(row) for row in rows},
                    "merchant": {row.merchant or row.description for row in rows},
                    "payment_method": {row.payment_method for row in rows if row.payment_method},
                    "account": {row.account_label for row in rows if row.account_label},
                    "transaction_kind": {row.kind for row in rows if row.kind},
                    "reference": {row.reference for row in rows if row.reference},
                }
                grounded = ground_query(
                    actual.model_dump(mode="json", exclude_none=True),
                    case["question"].casefold(), context, available_months, available_values,
                )
                actual_data = StatementQuery.model_validate(grounded).model_dump(mode="json", exclude_none=True)
                actual_scope = actual_data.get("scope", {})
                actual_scope = {key: value for key, value in actual_scope.items() if value not in (None, {}, "")}
                if actual_data.get("operation") in {"clarify", "unsupported"}:
                    actual_scope = {}
                if expected.get("comparison") is not None:
                    actual_comparison = actual_data.get("comparison") or {}
                    actual_comparison = {
                        key: value for key, value in actual_comparison.items()
                        if value not in (None, {}, "")
                    }
                else:
                    actual_comparison = None
                mismatch = {
                    "operation": actual_data.get("operation") != expected["operation"],
                    "metric": actual_data.get("metric") != expected["metric"],
                    "scope": actual_scope != expected["scope"],
                    "group_by": expected["operation"] == "breakdown" and actual_data.get("group_by") != expected["group_by"],
                    "rank_direction": expected["operation"] == "breakdown" and actual_data.get("rank_direction") != expected["rank_direction"],
                    "include_all_groups": expected["operation"] == "breakdown" and actual_data.get("include_all_groups") != expected["include_all_groups"],
                    "limit": (
                        expected["operation"] in {"breakdown", "largest", "list", "duplicates"}
                        and not expected.get("include_all_groups", False)
                        and actual_data.get("limit") != expected["limit"]
                    ),
                    "comparison": expected.get("comparison") is not None and actual_comparison != expected["comparison"],
                }
                errors = [field for field, different in mismatch.items() if different]
                detail = f"plan={actual_data}; expected={expected}"
                results.append(Result("model-plan", case["question"], not errors, detail if errors else "plan matches label"))
            except Exception as error:
                results.append(Result("model-plan", f"case {index}: {case.get('question', '')}", False, f"{type(error).__name__}: {error}"))
        return results

    return asyncio.run(collect())


def generated_model_cases(rows, seed: int = 4172026, count: int = 48) -> list[dict[str, str]]:
    """Build varied natural-language cases from the values in a statement."""
    rng = Random(seed)
    months = sorted({row.date.strftime("%Y-%m") for row in rows})
    if not months:
        return []

    month_names = {
        month: date.fromisoformat(f"{month}-01").strftime("%B %Y")
        for month in months
    }
    metric_forms = {
        "spending": (
            ("How much did I spend in {period}?", "total", "spending"),
            ("What were my expenses for {period}?", "total", "spending"),
            ("Show gross spending during {period}.", "total", "spending"),
            ("What was my expense total for {period}?", "total", "spending"),
            ("Add up the spending recorded for {period}.", "total", "spending"),
        ),
        "debits": (
            ("How much money went out in {period}?", "total", "debits"),
            ("What was the total of my debit transactions in {period}?", "total", "debits"),
            ("How many debits were recorded in {period}?", "count", "debits"),
            ("What amount was paid out in {period}?", "total", "debits"),
            ("How many outgoing transactions appear in {period}?", "count", "debits"),
        ),
        "credits": (
            ("How much money came in during {period}?", "total", "credits"),
            ("What is the total credit amount for {period}?", "total", "credits"),
            ("How many incoming transactions were recorded in {period}?", "count", "credits"),
            ("How much was credited to my accounts in {period}?", "total", "credits"),
            ("What was the total amount received in {period}?", "total", "credits"),
        ),
        "income": (
            ("How much income was recorded in {period}?", "total", "income"),
            ("What did I earn during {period}?", "total", "income"),
            ("How many income transactions are there in {period}?", "count", "income"),
            ("What were my recorded earnings in {period}?", "total", "income"),
            ("How many salary or earnings deposits were recorded in {period}?", "count", "income"),
        ),
        "refunds": (
            ("How much was refunded in {period}?", "total", "refunds"),
            ("What is the total value of refund credits for {period}?", "total", "refunds"),
            ("How many refunds are recorded in {period}?", "count", "refunds"),
            ("How much money was returned to me as refunds in {period}?", "total", "refunds"),
            ("How many refund transactions were credited in {period}?", "count", "refunds"),
        ),
    }

    cases: list[dict[str, str]] = []
    metric_cases = []
    for forms in metric_forms.values():
        month = rng.choice(months)
        for template, operation, metric in forms:
            metric_cases.append({
                "question": template.format(period=month_names[month]),
                "operation": operation,
                "metric": metric,
                "scope_json": json.dumps({"month": month}, separators=(",", ":")),
                "comparison_json": "",
                "group_by": "category",
                "rank_direction": "highest",
                "limit": "5",
            })
    cases.extend(metric_cases)

    ordered_dates = sorted({row.date.isoformat() for row in rows})
    if len(ordered_dates) > 2:
        start = ordered_dates[len(ordered_dates) // 3]
        end = ordered_dates[(len(ordered_dates) * 2) // 3]
        cases.append({
            "question": f"Show debit spending from {start} through {end}.",
            "operation": "total",
            "metric": "debits",
            "scope_json": json.dumps({"start_date": start, "end_date": end}),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })

    debit_months = [
        month for month in months
        if any(row.direction == "debit" and row.date.strftime("%Y-%m") == month for row in rows)
    ]
    if debit_months:
        month = rng.choice(debit_months)
        cases.append({
            "question": f"How many debit transactions were over ₹100.00 in {month_names[month]}?",
            "operation": "count",
            "metric": "debits",
            "scope_json": json.dumps({
                "month": month, "amount": {"operator": "gt", "rupees": "100.00"},
            }),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })
        comparison_months = [month for month in months if month.startswith("2024-")]
        if len(comparison_months) >= 2:
            first, second = comparison_months[:2]
            first_name, second_name = month_names[first], month_names[second]
            cases.append({
                "question": (
                    f"Compare debit spending for transactions between ₹100.00 and ₹500.00 "
                    f"in {first_name} and {second_name}."
                ),
                "operation": "compare",
                "metric": "debits",
                "scope_json": json.dumps({
                    "month": first,
                    "amount_range": {"minimum_rupees": "100.00", "maximum_rupees": "500.00"},
                }),
                "comparison_json": json.dumps({"month": second}),
                "group_by": "category",
                "rank_direction": "highest",
                "limit": "5",
            })
        cases.append({
            "question": f"How many debit transactions in {month_names[month]} were between ₹100.00 and ₹500.00?",
            "operation": "count",
            "metric": "debits",
            "scope_json": json.dumps({
                "month": month,
                "amount_range": {"minimum_rupees": "100.00", "maximum_rupees": "500.00"},
            }),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })

    merchants = sorted({row.merchant or row.description for row in rows if row.direction == "debit"})
    methods = sorted({row.payment_method for row in rows if row.payment_method})
    categories = sorted({spending_category(row) for row in rows if row.direction == "debit"})
    if merchants and methods and categories:
        for _ in range(min(8, count // 6)):
            merchant = rng.choice(merchants)
            method = rng.choice(methods)
            category = rng.choice(categories)
            month = rng.choice(months)
            cases.append({
                "question": f"How much did I spend at {merchant} by {method} for {category} in {month_names[month]}?",
                "operation": "total",
                "metric": "spending",
                "scope_json": json.dumps({
                    "month": month, "merchant": merchant,
                    "payment_method": method, "category": category,
                }, ensure_ascii=False, separators=(",", ":")),
                "comparison_json": "",
                "group_by": "category",
                "rank_direction": "highest",
                "limit": "5",
            })

    if len(months) >= 2 and categories:
        first, second = rng.sample(months, 2)
        category = rng.choice(categories)
        cases.append({
            "question": (
                f"Compare {category} spending in "
                f"{month_names[first]} and {month_names[second]}."
            ),
            "operation": "compare",
            "metric": "spending",
            "scope_json": json.dumps({"month": first, "category": category}),
            "comparison_json": json.dumps({"month": second}),
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })

    if len(months) >= 2:
        first, second = months[:2]
        cases.append({
            "question": (
                f"Compare net spending after refunds in {month_names[first]} and {month_names[second]}."
            ),
            "operation": "compare",
            "metric": "net_spending",
            "scope_json": json.dumps({"month": first}, separators=(",", ":")),
            "comparison_json": json.dumps({"month": second}, separators=(",", ":")),
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })

    if methods:
        cases.append({
            "question": "Break down my spending by payment method.",
            "operation": "breakdown",
            "metric": "spending",
            "scope_json": "{}",
            "comparison_json": "",
            "group_by": "payment_method",
            "rank_direction": "none",
            "limit": "5",
        })

    if merchants:
        merchant = rng.choice(merchants)
        month = rng.choice(months)
        cases.append({
            "question": f"List transactions at {merchant} during {month_names[month]}.",
            "operation": "list",
            "metric": "transactions",
            "scope_json": json.dumps({"merchant": merchant, "month": month}),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })

    cases.extend([
        {
            "question": "What was the weather yesterday?", "operation": "unsupported",
            "metric": "spending", "scope_json": "{}", "comparison_json": "",
            "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": "What is my current bank balance?", "operation": "unsupported",
            "metric": "spending", "scope_json": "{}", "comparison_json": "",
            "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
    ])
    mandatory_cases = [
        *(metric_cases if count >= 48 else []),
        {
            "question": "What is the average debit amount per transaction?",
            "operation": "average", "metric": "debits", "scope_json": "{}",
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
        {
            "question": "Show my three largest debit transactions.",
            "operation": "largest", "metric": "debits", "scope_json": "{}",
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "3",
        },
        {
            "question": "Were there any duplicate charges in this statement?",
            "operation": "duplicates", "metric": "spending", "scope_json": "{}",
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "5",
        },
    ]
    if count >= 48 and merchants:
        merchant = rng.choice(merchants)
        month = rng.choice(months)
        mandatory_cases.append({
            "question": f"List transactions at {merchant} during {month_names[month]}.",
            "operation": "list",
            "metric": "transactions",
            "scope_json": json.dumps({"merchant": merchant, "month": month}),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })
    multi_value_templates = {
        "category": "How much did I spend on {first} or {second}?",
        "merchant": "How much did I spend at {first} or {second}?",
        "payment_method": "How much did I spend using {first} or {second}?",
        "account": "How much did I spend from {first} or {second} account?",
        "transaction_kind": (
            "How much did I spend on transactions marked as {first} or {second}?"
        ),
        "reference": "How much did I spend with reference {first} or {second}?",
    }
    observed_values = {
        "category": {spending_category(row) for row in rows},
        "merchant": {row.merchant or row.description for row in rows},
        "payment_method": {row.payment_method for row in rows if row.payment_method},
        "account": {row.account_label for row in rows if row.account_label},
        "transaction_kind": {row.kind for row in rows if row.kind},
        "reference": {row.reference for row in rows if row.reference},
    }
    for field, template in multi_value_templates.items():
        labels = sorted(observed_values[field], key=str.casefold)
        if len(labels) < 2:
            continue
        first, second = labels[:2]
        mandatory_cases.append({
            "question": template.format(first=first, second=second),
            "operation": "clarify",
            "metric": "spending",
            "scope_json": "{}",
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "5",
        })
    if months:
        month = rng.choice(months)
        mandatory_cases.append({
            "question": f"What was my net spending after refunds in {month_names[month]}?",
            "operation": "total", "metric": "net_spending",
            "scope_json": json.dumps({"month": month}, separators=(",", ":")),
            "comparison_json": "", "group_by": "category", "rank_direction": "highest", "limit": "5",
        })

    # Keep multi-filter ranking intent in every generated model batch. Random
    # sampling alone can leave these planner cases out of a short evaluation.
    if merchants and methods and months:
        merchant_method = rng.choice(methods)
        ranked_month = rng.choice(months)
        mandatory_cases.append({
            "question": (
                f"Which merchants had the highest debit spending by "
                f"{merchant_method} in {month_names[ranked_month]}?"
            ),
            "operation": "breakdown",
            "metric": "debits",
            "scope_json": json.dumps({
                "month": ranked_month, "payment_method": merchant_method,
            }, separators=(",", ":")),
            "comparison_json": "",
            "group_by": "merchant",
            "rank_direction": "highest",
            "limit": "5",
        })
    if methods and ordered_dates:
        ranked_method = rng.choice(methods)
        start = ordered_dates[len(ordered_dates) // 3]
        end = ordered_dates[(len(ordered_dates) * 2) // 3]
        mandatory_cases.append({
            "question": (
                f"Show the top three categories for debit transactions paid by "
                f"{ranked_method} over ₹100 from {start} through {end}."
            ),
            "operation": "breakdown",
            "metric": "debits",
            "scope_json": json.dumps({
                "start_date": start,
                "end_date": end,
                "payment_method": ranked_method,
                "amount": {"operator": "gt", "rupees": "100"},
            }, separators=(",", ":")),
            "comparison_json": "",
            "group_by": "category",
            "rank_direction": "highest",
            "limit": "3",
        })

    mandatory_questions = {case["question"] for case in mandatory_cases}
    optional_cases = [case for case in cases if case["question"] not in mandatory_questions]
    rng.shuffle(optional_cases)
    selected = [*mandatory_cases, *optional_cases[:max(0, count - len(mandatory_cases))]]
    rng.shuffle(selected)
    return selected


def check_generated_model_case_coverage(rows) -> list[Result]:
    cases = generated_model_cases(rows)

    def run():
        operations = {case["operation"] for case in cases}
        metrics = {case["metric"] for case in cases}
        scopes = [json.loads(case["scope_json"]) for case in cases]
        assert {
            "total", "count", "average", "breakdown", "compare", "list",
            "largest", "duplicates", "unsupported",
        } <= operations
        assert {
            "spending", "income", "credits", "debits", "refunds",
            "net_spending", "transactions",
        } <= metrics
        for metric in ("spending", "income", "credits", "debits", "refunds"):
            variations = {case["question"] for case in cases if case["metric"] == metric}
            assert len(variations) >= 5, f"Need several phrasings for {metric}; found {len(variations)}"
        assert any("amount" in scope for scope in scopes)
        assert any("amount_range" in scope for scope in scopes)
        assert any("start_date" in scope and "end_date" in scope for scope in scopes)
        assert any(len(scope) >= 3 for scope in scopes)
        multi_value_templates = {
            "category": "How much did I spend on {first} or {second}?",
            "merchant": "How much did I spend at {first} or {second}?",
            "payment_method": "How much did I spend using {first} or {second}?",
            "account": "How much did I spend from {first} or {second} account?",
            "transaction_kind": (
                "How much did I spend on transactions marked as {first} or {second}?"
            ),
            "reference": "How much did I spend with reference {first} or {second}?",
        }
        observed_values = {
            "category": {spending_category(row) for row in rows},
            "merchant": {row.merchant or row.description for row in rows},
            "payment_method": {row.payment_method for row in rows if row.payment_method},
            "account": {row.account_label for row in rows if row.account_label},
            "transaction_kind": {row.kind for row in rows if row.kind},
            "reference": {row.reference for row in rows if row.reference},
        }
        for field, template in multi_value_templates.items():
            labels = sorted(observed_values[field], key=str.casefold)
            if len(labels) >= 2:
                question = template.format(first=labels[0], second=labels[1])
                assert any(
                    case["operation"] == "clarify" and case["question"] == question
                    for case in cases
                ), f"Missing generated multi-value clarification case for {field}"
        ranked_filter_cases = [
            case for case in cases
            if case["operation"] == "breakdown"
            and len(json.loads(case["scope_json"])) >= 2
        ]
        if any(row.payment_method for row in rows):
            assert any(
                case["group_by"] == "merchant"
                and "month" in json.loads(case["scope_json"])
                and "payment_method" in json.loads(case["scope_json"])
                for case in ranked_filter_cases
            )
            assert any(
                case["limit"] == "3"
                and "amount" in json.loads(case["scope_json"])
                and "start_date" in json.loads(case["scope_json"])
                and "payment_method" in json.loads(case["scope_json"])
                for case in ranked_filter_cases
            )
        net_case = next(case for case in cases if case["metric"] == "net_spending")
        question = net_case["question"].casefold().rstrip("?!.,")
        grounded = ground_query(
            {"operation": "total", "metric": "net_spending", "scope": {}},
            question, question, sorted({row.date.strftime("%Y-%m") for row in rows}),
        )
        assert grounded["metric"] == "net_spending"
        assert grounded["scope"].get("month") == json.loads(net_case["scope_json"])["month"]
        return f"{len(cases)} cases include core operations and combined filters"

    return [outcome("model-case-coverage", "required intents and filters", run)]


def check_generated_model_cases(rows, seed: int = 4172026, count: int = 48) -> list[Result]:
    """Run generated paraphrases through the same local model used by the agent."""
    from tempfile import TemporaryDirectory

    extended_rows = [*rows, *generated_high_cardinality_rows(line_offset=len(rows))]
    cases = [] if count == 1 else generated_model_cases(extended_rows, seed, count)
    cases.append({
        "question": (
            "How much did I spend at Merchant 59 by Channel 59 "
            "for Category 59 in March 2025?"
        ),
        "operation": "total",
        "metric": "spending",
        "scope_json": json.dumps({
            "merchant": "Merchant 59", "payment_method": "channel 59",
            "category": "Category 59", "month": "2025-03",
        }),
        "comparison_json": "",
        "group_by": "category",
        "rank_direction": "highest",
        "limit": "5",
    })
    with TemporaryDirectory(prefix="finsight-eval-") as folder:
        path = Path(folder) / "generated_cases.csv"
        fields = [
            "question", "operation", "metric", "scope_json", "comparison_json",
            "group_by", "rank_direction", "limit",
        ]
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows(cases)
        return check_model_cases(path, extended_rows)


def check_uploaded_statement_model_cases(rows, seed: int = 4172026, count: int = 48) -> list[Result]:
    """Score generated questions against an uploaded statement without adding rows."""
    from tempfile import TemporaryDirectory

    cases = generated_model_cases(rows, seed, count)
    with TemporaryDirectory(prefix="finsight-upload-eval-") as folder:
        path = Path(folder) / "generated_cases.csv"
        fields = [
            "question", "operation", "metric", "scope_json", "comparison_json",
            "group_by", "rank_direction", "limit",
        ]
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields)
            writer.writeheader()
            writer.writerows(cases)
        return check_model_cases(path, rows)


def generated_high_cardinality_rows(count: int = 60, line_offset: int = 0):
    """Create labels beyond the model prompt's short value inventory."""
    rows = []
    for index in range(count):
        label = f"{index:02d}"
        rows.append(parse_transaction({
            "date": "2025-03-01",
            "description": f"Purchase {label}",
            "amount": f"{index + 1}.00",
            "type": "debit",
            "reference": f"HC-{label}",
            "merchant": f"Merchant {index:02d}",
            "category": f"Category {index:02d}",
            "payment_method": f"Channel {index:02d}",
            "account_label": f"Account {index:02d}",
            "transaction_kind": "purchase",
        }, index + line_offset + 2))
    return rows



def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=4172026)
    parser.add_argument("--rows", type=int, default=500)
    parser.add_argument(
        "--statement", type=Path,
        help="Run core calculation checks against this imported transaction CSV.",
    )
    parser.add_argument(
        "--cases", type=Path,
        help="Optional CSV with question,operation,metric,scope_json,comparison_json,group_by,rank_direction,limit columns.",
    )
    parser.add_argument(
        "--generated-model-cases", action="store_true",
        help="Also score generated natural-language variations with the local Ollama model.",
    )
    parser.add_argument(
        "--model-case-count", type=int, default=48,
        help="Number of generated question cases to sample (default: 48).",
    )
    parser.add_argument(
        "--minimal-model-cases", action="store_true",
        help="Score generated questions using a CSV with only the four required columns.",
    )
    parser.add_argument(
        "--agent-smoke-cases", action="store_true",
        help="Run representative questions through the full CLI and MCP tool path.",
    )
    parser.add_argument(
        "--generated-agent-cases", action="store_true",
        help="Run generated questions through the full CLI and MCP path and check returned values.",
    )
    parser.add_argument(
        "--agent-case-count", type=int, default=8,
        help="Maximum generated CLI/MCP questions to check (default: 8).",
    )
    args = parser.parse_args()
    if args.statement:
        try:
            rows = read_statement(args.statement)
        except (OSError, StatementError) as error:
            print(f"Could not read statement: {error}", file=sys.stderr)
            return 2
        results = check_statement_calculations(rows) + check_import_edge_cases()
    else:
        rows = generated_transactions(args.seed, args.rows)
        results = (
            check_query_calculations(rows)
            + check_question_grounding(rows)
            + check_import_edge_cases()
            + check_sample_category_uncertainty()
            + check_custom_transaction_labels()
            + check_high_cardinality_inventory()
            + check_follow_up_grounding()
            + check_generated_model_case_coverage(rows)
            + check_minimal_csv_behavior(minimal_csv_transactions())
        )
    results.extend(check_weekly_question_variants(rows))
    if args.cases:
        from src.agent.graph import AgentError

        try:
            results.extend(check_model_cases(args.cases, rows))
        except AgentError as error:
            print(
                f"Rows checked: {len(rows)} · Cases: {len(results)} · "
                f"Passed: {sum(result.passed for result in results)} · Failed: "
                f"{sum(not result.passed for result in results)}"
            )
            print(f"Live model cases were not run: {error}")
            return 2
    if args.generated_model_cases:
        from src.agent.graph import AgentError

        try:
            if args.statement:
                results.extend(check_uploaded_statement_model_cases(
                    rows, args.seed, args.model_case_count,
                ))
            else:
                results.extend(check_generated_model_cases(rows, args.seed, args.model_case_count))
        except AgentError as error:
            print(
                f"Rows checked: {len(rows)} · Cases: {len(results)} · "
                f"Passed: {sum(result.passed for result in results)} · Failed: "
                f"{sum(not result.passed for result in results)}"
            )
            print(f"Generated model cases were not run: {error}")
            return 2
    if args.minimal_model_cases:
        from src.agent.graph import AgentError

        try:
            results.extend(check_minimal_csv_model_cases(minimal_csv_transactions()))
        except AgentError as error:
            print(
                f"Rows checked: {len(rows)} · Cases: {len(results)} · "
                f"Passed: {sum(result.passed for result in results)} · Failed: "
                f"{sum(not result.passed for result in results)}"
            )
            print(f"Minimal-CSV model cases were not run: {error}")
            return 2
    if args.agent_smoke_cases:
        if args.statement:
            smoke_statement, smoke_rows = args.statement, rows
        else:
            smoke_statement = Path(__file__).resolve().parents[1] / "Dataset" / "sample_transactions.csv"
            smoke_rows = read_statement(smoke_statement)
        results.extend(check_agent_smoke_cases(smoke_statement, smoke_rows))
    if args.generated_agent_cases:
        results.extend(check_generated_agent_cases(
            rows, args.seed, args.agent_case_count, args.statement,
        ))
    failures = [result for result in results if not result.passed]
    print(f"Rows checked: {len(rows)} · Cases: {len(results)} · Passed: {len(results) - len(failures)} · Failed: {len(failures)}")
    agent_checks = [result for result in results if result.family == "agent-e2e"]
    if agent_checks:
        passed = sum(result.passed for result in agent_checks)
        print(f"End-to-end app checks: {passed}/{len(agent_checks)} passed")
    generated_agent_checks = [
        result for result in results if result.family == "generated-agent-e2e"
    ]
    if generated_agent_checks:
        passed = sum(result.passed for result in generated_agent_checks)
        print(f"Generated answer checks: {passed}/{len(generated_agent_checks)} passed")
    matrix_check = next((result for result in results if result.family == "filter-matrix"), None)
    if matrix_check and matrix_check.passed:
        print(f"Filter matrix: {matrix_check.detail}")
    for result in results:
        if not result.passed:
            print(f"FAIL [{result.family}] {result.case}: {result.detail}")
    if failures:
        return 1
    print("All generated checks passed. These cover calculation and normalization logic; they do not prove LLM intent recognition for arbitrary wording.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
