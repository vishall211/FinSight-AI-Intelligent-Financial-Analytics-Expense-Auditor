"""Generated-data checks for exact CSV parsing and query calculations."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from random import Random
import unittest

from src.agent.statement_profile import statement_profile_answer
from src.agent.query_planner import (
    PeriodError,
    comparison_arguments,
    ground_query,
    split_compound_question,
    total_arguments,
    unsupported_transaction_request,
    whole_statement_rank,
)
from src.agent.query_engine import OPERATION_METRICS, StatementQuery, query_statement_rows
from src.audit import INCOME_KINDS, summarize
from src.transactions import StatementError, parse_transaction, read_statement


SEED = 4172026


def generated_transactions(seed=SEED, count=80):
    rng = Random(seed)
    merchants = ["Market One", "Transit Co", "Cinema House", "Cloud Music"]
    categories = ["Groceries", "Transport", "Entertainment", "Subscriptions"]
    rows = []
    for index in range(count):
        is_credit = rng.random() < 0.24
        kind = "income" if is_credit and rng.random() < 0.7 else (
            "refund" if is_credit else "purchase"
        )
        month_offset = rng.randrange(6)
        year, month = 2025, 1 + month_offset
        day = rng.randrange(1, 28)
        merchant_index = rng.randrange(len(merchants))
        amount_paise = rng.randrange(100, 250_000)
        rows.append(parse_transaction({
            "date": date(year, month, day).isoformat(),
            "description": merchants[merchant_index],
            "amount": f"{Decimal(amount_paise) / 100:.2f}",
            "type": "credit" if is_credit else "debit",
            "merchant": merchants[merchant_index],
            "category": categories[merchant_index],
            "transaction_kind": kind,
        }, index + 2))
    return rows


def query(rows, operation, metric="spending", **kwargs):
    spec = StatementQuery(operation=operation, metric=metric, **kwargs)
    return query_statement_rows(rows, spec)


class FinancialQueryTests(unittest.TestCase):
    def test_held_out_wording_maps_to_the_requested_financial_operation(self):
        months = ["2026-09", "2026-10", "2026-11"]
        expected_rankings = (
            ("Where did most of my money go?", "category", "spending", "highest"),
            ("What was my biggest expense bucket?", "category", "spending", "highest"),
            ("Which month was my priciest?", "month", "spending", "highest"),
            ("Which month had the highest outflow?", "month", "debits", "highest"),
            ("What was the least expensive day?", "date", "spending", "lowest"),
        )
        for question, group_by, metric, direction in expected_rankings:
            with self.subTest(question=question):
                plan = whole_statement_rank(question.casefold())
                self.assertIsNotNone(plan)
                self.assertEqual(plan["group_by"], group_by)
                self.assertEqual(plan["metric"], metric)
                self.assertEqual(plan["rank_direction"], direction)

    def test_ranked_group_questions_keep_requested_count_and_plural_default(self):
        cases = (
            ("Top 3 categories by spending", "category", 3),
            ("Top three categories by spending", "category", 3),
            ("What are my top spending categories?", "category", 5),
            ("Which month had the highest spending?", "month", 1),
            ("Top three merchants by total spending", "merchant", 3),
        )
        for question, group, limit in cases:
            with self.subTest(question=question):
                plan = whole_statement_rank(question.casefold())
                self.assertIsNotNone(plan)
                self.assertEqual(plan["group_by"], group)
                self.assertEqual(plan["limit"], limit)

    def test_debit_ranking_groups_totals_instead_of_listing_largest_rows(self):
        question = "Which weekday had the highest debit total?"
        plan = ground_query(
            {
                "operation": "largest", "metric": "debits", "scope": {},
                "group_by": "weekday", "rank_direction": "highest", "limit": 1,
            },
            question.casefold(), question.casefold(), ["2025-01"],
        )
        self.assertEqual(plan["operation"], "breakdown")
        self.assertEqual(plan["metric"], "debits")
        self.assertEqual(plan["group_by"], "weekday")

    def test_cash_spending_recovers_the_payment_method_filter(self):
        question = "Show the top three categories for cash spending over ₹100 in April 2024."
        plan = ground_query(
            {
                "operation": "breakdown", "metric": "spending", "scope": {
                    "month": "2024-04", "amount": {"operator": "gt", "rupees": "100"},
                }, "group_by": "category", "rank_direction": "highest", "limit": 3,
            },
            question.casefold(), question.casefold(), ["2024-04"],
            {"payment_method": {"cash", "card", "upi"}},
        )
        self.assertEqual(plan["scope"].get("payment_method"), "cash")

    def test_filtered_rank_recovers_date_range_and_clears_all_groups(self):
        question = (
            "Show the top three categories for debit transactions paid by upi "
            "over ₹100 from 2025-01-20 through 2025-02-21."
        )
        plan = ground_query(
            {
                "operation": "breakdown", "metric": "debits", "scope": {
                    "payment_method": "upi",
                    "amount": {"operator": "gt", "rupees": "100"},
                }, "group_by": "category", "rank_direction": "highest",
                "limit": 3, "include_all_groups": True,
            },
            question.casefold(), question.casefold(), ["2025-01", "2025-02"],
            {"payment_method": {"upi", "card"}},
        )
        self.assertEqual(plan["scope"].get("start_date"), "2025-01-20")
        self.assertEqual(plan["scope"].get("end_date"), "2025-02-21")
        self.assertFalse(plan["include_all_groups"])

    def test_invalid_date_range_ranking_asks_for_clarification(self):
        question = "Show the top categories from 2025-02-21 through 2025-01-20."
        plan = ground_query(
            {
                "operation": "breakdown", "metric": "spending", "scope": {},
                "group_by": "category", "rank_direction": "highest", "limit": 5,
            },
            question.casefold(), question.casefold(), ["2025-01", "2025-02"],
        )
        self.assertEqual(plan["operation"], "clarify")
        self.assertIn("start date", plan["clarification"])

    def test_multiple_observed_filter_values_are_never_silently_dropped(self):
        cases = (
            (
                "How much did I spend on Groceries and Dining in September 2026?",
                {"category": {"Groceries", "Dining"}},
                {"month": "2026-09", "category": "Groceries"},
            ),
            (
                "How much did I spend at Fresh Basket or Book Lane?",
                {"merchant": {"Fresh Basket", "Book Lane"}},
                {"merchant": "Fresh Basket"},
            ),
            (
                "How much did I spend using UPI and card in September 2026?",
                {"payment_method": {"upi", "card"}},
                {"month": "2026-09", "payment_method": "upi"},
            ),
            (
                "How much did I spend from Main or Savings account?",
                {"account": {"Main", "Savings"}},
                {"account": "Main"},
            ),
            (
                "How much did I spend on transactions marked as purchase or refund?",
                {"transaction_kind": {"purchase", "refund"}},
                {"transaction_kind": "purchase"},
            ),
            (
                "How much did I spend with reference REF-1 or REF-2?",
                {"reference": {"REF-1", "REF-2"}},
                {"reference": "REF-1"},
            ),
        )
        for question, values, scope in cases:
            with self.subTest(question=question):
                plan = ground_query(
                    {
                        "operation": "total", "metric": "spending", "scope": scope,
                    },
                    question.casefold(), question.casefold(), ["2026-09"], values,
                )
                self.assertEqual(plan["operation"], "clarify")
                self.assertEqual(plan["scope"], {})

    def test_comma_separated_three_value_filter_clarifies_all_values(self):
        question = "How much did I spend on Groceries, Dining, and Shopping?"
        plan = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {"category": "Groceries"},
            },
            question.casefold(), question.casefold(), [],
            {"category": {"Groceries", "Dining", "Shopping"}},
        )
        self.assertEqual(plan["operation"], "clarify")
        self.assertIn("Groceries, Dining, or Shopping", plan["clarification"])

    def test_comparison_keeps_both_named_values_in_separate_scopes(self):
        question = "Compare spending on Groceries and Dining."
        plan = ground_query(
            {
                "operation": "compare", "metric": "spending",
                "scope": {"category": "Groceries"},
                "comparison": {"category": "Dining"},
            },
            question.casefold(), question.casefold(), [],
            {"category": {"Groceries", "Dining"}},
        )
        self.assertEqual(plan["operation"], "compare")
        self.assertEqual(plan["scope"].get("category"), "Groceries")
        self.assertEqual(plan["comparison"].get("category"), "Dining")

    def test_unconnected_category_words_in_a_payment_filter_do_not_trigger_clarification(self):
        question = "How much did I spend at Rail Connect by bank transfer for Health?"
        plan = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {
                    "merchant": "Rail Connect",
                    "payment_method": "bank transfer",
                    "category": "Health",
                },
            },
            question.casefold(), question.casefold(), ["2025-01"],
            {
                "merchant": {"Rail Connect"},
                "payment_method": {"bank transfer"},
                "category": {"Transfer", "Health"},
            },
        )
        self.assertEqual(plan["operation"], "total")
        self.assertEqual(plan["scope"].get("category"), "Health")

    def test_transaction_kind_comparison_is_not_routed_as_category_comparison(self):
        question = "How much did I spend on transactions marked as internal transfer or purchase?"
        self.assertIsNone(statement_profile_answer(question.casefold(), generated_transactions()))

    def test_cash_inflow_is_not_mistaken_for_cash_payment_method(self):
        question = "How much cash came in during September 2026?"
        grounded = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {"payment_method": "cash"},
            },
            question.casefold(), question.casefold(), ["2026-09"],
            {"payment_method": {"cash", "card", "upi"}},
        )
        self.assertEqual(grounded["metric"], "credits")
        self.assertEqual(grounded["scope"].get("month"), "2026-09")
        self.assertNotIn("payment_method", grounded["scope"])

    def test_outgoings_comparison_uses_all_debits(self):
        question = "Compare my outgoings in September and November 2026."
        plan = comparison_arguments(question.casefold(), ["2026-09", "2026-10", "2026-11"])
        self.assertIsNotNone(plan)
        self.assertEqual(plan["metric"], "debits")

    def test_compound_question_split_keeps_month_comparison_together(self):
        compound_questions = (
            (
                "Compare spending in September and October 2026, and tell me my net worth.",
                ["Compare spending in September and October 2026", "tell me my net worth"],
            ),
            (
                "How much did I spend in November, and what is my current balance?",
                ["How much did I spend in November", "what is my current balance"],
            ),
            (
                "How much did I earn? What did I spend?",
                ["How much did I earn", "What did I spend"],
            ),
            (
                "How much did I spend in November. What was my income?",
                ["How much did I spend in November", "What was my income"],
            ),
            (
                "Compare grocery spending in January and February 2024.",
                ["Compare grocery spending in January and February 2024."],
            ),
            (
                "How much did I spend at Food and Drug in March?",
                ["How much did I spend at Food and Drug in March?"],
            ),
            (
                "Break down spending by debit and credit.",
                ["Break down spending by debit and credit."],
            ),
            (
                "Show spending by merchant; category.",
                ["Show spending by merchant; category."],
            ),
        )
        for question, expected in compound_questions:
            with self.subTest(question=question):
                self.assertEqual(split_compound_question(question), expected)

    def test_weekly_spending_uses_iso_weeks_and_year_scope(self):
        question = "How much did I spend each week in 2026?"
        arguments = ground_query(
            {"operation": "total", "metric": "spending", "scope": {}},
            question.casefold(), question.casefold(), ["2026-01", "2026-12"],
        )
        self.assertEqual(arguments["operation"], "breakdown")
        self.assertEqual(arguments["group_by"], "week")
        self.assertEqual(arguments["rank_direction"], "none")
        self.assertTrue(arguments["include_all_groups"])
        self.assertEqual(arguments["scope"]["start_date"], "2026-01-01")
        self.assertEqual(arguments["scope"]["end_date"], "2026-12-31")

    def test_weekly_rollup_returns_every_week_and_preserves_named_month(self):
        start = date(2025, 1, 1)
        rows = [
            parse_transaction({
                "date": date.fromordinal(start.toordinal() + index * 7).isoformat(),
                "description": "Market", "amount": "1.00", "type": "debit",
            }, index + 2)
            for index in range(30)
        ]
        question = "How much did I spend each week in 2025?"
        arguments = ground_query(
            {"operation": "total", "metric": "spending", "scope": {}},
            question.casefold(), question.casefold(), ["2025-01", "2025-08"],
        )
        result = query_statement_rows(rows, StatementQuery.model_validate(arguments))
        self.assertEqual(len(result["groups"]), 30)
        self.assertTrue(result["answer"].startswith("Gross spending by ISO week"))

        month_question = "Show weekly spending in January 2025."
        month_arguments = ground_query(
            {"operation": "total", "metric": "spending", "scope": {}},
            month_question.casefold(), month_question.casefold(), ["2025-01"],
        )
        self.assertEqual(month_arguments["scope"].get("month"), "2025-01")
        self.assertNotIn("start_date", month_arguments["scope"])

    def test_iso_week_grouping_handles_year_boundary(self):
        rows = [
            parse_transaction({"date": "2025-12-31", "description": "A", "amount": "10.00", "type": "debit"}, 2),
            parse_transaction({"date": "2026-01-01", "description": "B", "amount": "20.00", "type": "debit"}, 3),
        ]
        result = query(rows, "breakdown", group_by="week", limit=5)
        self.assertEqual([group["label"] for group in result["groups"]], ["2026-W01"])
        self.assertEqual(result["groups"][0]["amount_paise"], 3000)

    def test_explicit_breakdown_field_overrides_the_model_default(self):
        examples = (
            ("Break down my spending by month.", "month"),
            ("Break down my spending by payment method.", "payment_method"),
            ("Group my spending by transaction kind.", "transaction_kind"),
        )
        for question, expected_group in examples:
            with self.subTest(question=question):
                grounded = ground_query(
                    {"operation": "breakdown", "metric": "spending", "group_by": "category", "scope": {}},
                    question.casefold(), question.casefold(), ["2025-01", "2025-02"],
                )
                self.assertEqual(grounded["operation"], "breakdown")
                self.assertEqual(grounded["group_by"], expected_group)
                self.assertEqual(grounded["rank_direction"], "none")
                self.assertTrue(grounded["include_all_groups"])

    def test_group_clarification_clears_unranked_breakdown_fields(self):
        question = "Break down spending by both merchant and category."
        grounded = ground_query(
            {
                "operation": "breakdown", "metric": "spending", "scope": {},
                "rank_direction": "none", "include_all_groups": True,
            },
            question.casefold(), question.casefold(), ["2025-01"],
        )
        self.assertEqual(grounded["operation"], "clarify")
        self.assertEqual(grounded["rank_direction"], "highest")
        self.assertFalse(grounded["include_all_groups"])

    def test_grounding_corrects_a_real_label_assigned_to_the_wrong_field(self):
        row = parse_transaction({
            "date": "2025-03-01", "description": "Purchase at Alpha",
            "amount": "25.00", "type": "debit", "merchant": "Alpha",
            "category": "Groceries", "payment_method": "ACH",
            "account_label": "Everyday", "transaction_kind": "purchase",
        }, 2)
        plan = {
            "operation": "total", "metric": "spending",
            "scope": {"merchant": "Alpha", "payment_method": "ACH", "account": "Groceries"},
        }
        values = {
            "category": {"Groceries"}, "merchant": {"Alpha"},
            "payment_method": {"ACH"}, "account": {"Everyday"},
            "transaction_kind": {"purchase"}, "reference": set(),
        }

        grounded = ground_query(
            plan,
            "How much did I spend at Alpha by ACH for Groceries in March 2025?".casefold(),
            "How much did I spend at Alpha by ACH for Groceries in March 2025?".casefold(),
            ["2025-03"], values,
        )

        self.assertEqual(grounded["scope"].get("category"), "Groceries")
        self.assertNotIn("account", grounded["scope"])
        result = query_statement_rows([row], StatementQuery.model_validate(grounded))
        self.assertEqual(result["total_paise"], 2500)

    def test_merchant_name_containing_transfer_is_not_a_kind_filter(self):
        question = "How much did I spend at Transfer to own savings by card for Transport in September 2026?"
        grounded = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {
                    "month": "2026-09", "category": "Transport",
                    "merchant": "Transfer to own savings", "payment_method": "card",
                    "transaction_kind": "internal_transfer",
                },
            },
            question.casefold(), question.casefold(), ["2026-09"],
            {
                "category": {"Transport"}, "merchant": {"Transfer to own savings"},
                "payment_method": {"card"}, "transaction_kind": {"internal_transfer"},
                "account": set(), "reference": set(),
            },
        )
        self.assertEqual(grounded["scope"].get("merchant"), "Transfer to own savings")
        self.assertNotIn("transaction_kind", grounded["scope"])

    def test_merchant_label_does_not_create_an_account_filter(self):
        question = "How much did I spend at Savings Account by UPI for Shopping in January 2025?"
        grounded = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {
                    "month": "2025-01", "merchant": "Savings Account",
                    "payment_method": "upi", "category": "Shopping", "account": "Savings",
                },
                "rank_direction": "none", "include_all_groups": True,
            },
            question.casefold(), question.casefold(), ["2025-01"],
            {
                "merchant": {"Savings Account"}, "payment_method": {"upi"},
                "category": {"Shopping"}, "account": {"Savings"},
                "transaction_kind": set(), "reference": set(),
            },
        )
        self.assertEqual(grounded["scope"].get("merchant"), "Savings Account")
        self.assertNotIn("account", grounded["scope"])
        self.assertEqual(grounded["rank_direction"], "highest")
        self.assertFalse(grounded["include_all_groups"])

    def test_spoken_outgoing_and_refund_counts_keep_the_requested_metric(self):
        examples = (
            ("What amount was paid out in March 2025?", "total", "debits"),
            ("What was the total amount received in March 2025?", "total", "credits"),
            ("How many outgoing transactions appear in January 2025?", "count", "debits"),
            ("How many refund transactions were credited in January 2025?", "count", "refunds"),
            ("How many salary or earnings deposits were recorded in January 2025?", "count", "income"),
        )
        for question, operation, metric in examples:
            with self.subTest(question=question):
                grounded = ground_query(
                    {"operation": "total", "metric": "spending", "scope": {}},
                    question.casefold(), question.casefold(), ["2025-01", "2025-03"],
                )
                self.assertEqual(grounded["operation"], operation)
                self.assertEqual(grounded["metric"], metric)

    def test_invalid_model_filters_can_be_recovered_from_the_question(self):
        import json
        from types import SimpleNamespace

        from src.agent.graph import recover_query_plan

        question = "How much did I spend at Transfer to own savings by card for Transport in September 2026?"
        raw = {
            "operation": "total", "metric": "spending",
            "scope": {
                "merchant": "Transfer to own savings", "payment_method": "card",
                "category": "Transport", "transaction_kind": "purchase",
                "amount": {"operator": "gt", "rupees": 0},
                "amount_range": {"minimum_rupees": 0, "maximum_rupees": 1000000000000},
            },
            "comparison": {},
        }
        recovered = recover_query_plan(
            {
                "parsed": None,
                "raw": SimpleNamespace(content=json.dumps(raw)),
            },
            question.casefold(), question.casefold(), ["2026-09"],
            {
                "category": {"Transport"}, "merchant": {"Transfer to own savings"},
                "payment_method": {"card"}, "transaction_kind": {"purchase"},
                "account": set(), "reference": set(),
            },
        )
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.scope.month, "2026-09")
        self.assertEqual(recovered.scope.merchant, "Transfer to own savings")
        self.assertEqual(recovered.scope.payment_method, "card")
        self.assertNotIn("transaction_kind", recovered.scope.model_dump(exclude_none=True))
        self.assertIsNone(recovered.scope.amount)
        self.assertIsNone(recovered.scope.amount_range)

    def test_amount_range_includes_both_boundaries(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": "Purchase", "amount": amount,
                "type": "debit",
            }, index + 2)
            for index, amount in enumerate(("99.99", "100.00", "500.00", "500.01"))
        ]
        result = query(rows, "total", "debits", scope={
            "amount_range": {"minimum_rupees": "100.00", "maximum_rupees": "500.00"},
        })
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["total_paise"], 60000)

    def test_comparison_reuses_amount_range_for_both_months(self):
        rows = [
            parse_transaction({
                "date": f"2025-{month:02d}-01", "description": "Purchase",
                "amount": amount, "type": "debit",
            }, index + 2)
            for index, (month, amount) in enumerate((
                (1, "100.00"), (1, "500.00"), (1, "50.00"),
                (2, "150.00"), (2, "500.00"), (2, "501.00"),
            ))
        ]
        result = query(
            rows, "compare", "debits",
            scope={"month": "2025-01", "amount_range": {
                "minimum_rupees": "100.00", "maximum_rupees": "500.00",
            }},
            comparison={"month": "2025-02"},
        )
        self.assertEqual(result["amount_paise"], 60000)
        self.assertEqual(result["comparison_amount_paise"], 65000)

    def test_unknown_credit_labels_are_disclosed_in_income_and_refund_totals(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": description,
                "amount": amount, "type": direction, "transaction_kind": kind,
            }, index + 2)
            for index, (description, amount, direction, kind) in enumerate((
                ("Salary", "50.00", "credit", "salary"),
                ("Incoming transfer", "10.00", "credit", ""),
                ("Refund", "4.00", "credit", "refund"),
                ("Reversal", "6.00", "credit", "reversal"),
                ("Payroll", "100.00", "credit", "income"),
                ("Cash purchase", "20.00", "debit", ""),
            ))
        ]

        income = query(rows, "total", "income")
        refunds = query(rows, "total", "refunds")
        net = query(rows, "total", "net_spending")
        spending = query(rows, "total", "spending")

        self.assertEqual(income["total_paise"], 15000)
        self.assertIn("could include earnings", income["answer"])
        self.assertIn("₹10.00", income["answer"])
        self.assertEqual(refunds["total_paise"], 400)
        self.assertIn("could include refunds", refunds["answer"])
        self.assertIn("reversal credit(s)", refunds["answer"])
        self.assertEqual(net["total_paise"], 1600)
        self.assertIn("does not subtract", net["answer"])
        self.assertEqual(spending["total_paise"], 2000)
        self.assertIn("unmarked transfers remain included", spending["answer"])
        self.assertEqual(summarize(rows)["income"], "150.00")
        self.assertEqual(summarize(rows)["unclassified_credits"], "10.00")

    def test_income_aliases_match_audit_and_agent_totals(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": kind, "amount": "1.00",
                "type": "credit", "transaction_kind": kind,
            }, index + 2)
            for index, kind in enumerate(sorted(INCOME_KINDS))
        ]

        result = query(rows, "total", "income")

        self.assertEqual(result["count"], len(INCOME_KINDS))
        self.assertEqual(result["total_paise"], len(INCOME_KINDS) * 100)
        self.assertEqual(summarize(rows)["income"], f"{len(INCOME_KINDS)}.00")

    def test_monthly_income_profile_uses_the_same_income_labels(self):
        rows = [
            parse_transaction({
                "date": "2025-01-15", "description": kind, "amount": "100.00",
                "type": "credit", "transaction_kind": kind,
            }, index + 2)
            for index, kind in enumerate(("salary", "payroll"))
        ]

        answer = statement_profile_answer("What is my monthly salary?", rows)

        self.assertIn("₹200.00", answer)
        self.assertIn("2025-01 ₹200.00", answer)

    def test_monthly_income_profile_discloses_unclassified_credits(self):
        rows = [parse_transaction({
            "date": "2025-01-15", "description": "Transfer in", "amount": "25.00",
            "type": "credit", "transaction_kind": "",
        }, 2)]

        answer = statement_profile_answer("What is my monthly salary?", rows)

        self.assertIn("No transactions are classified as income", answer)
        self.assertIn("₹25.00", answer)
        self.assertIn("could include earnings", answer)

    def test_statement_profile_answers_are_calculated_from_uploaded_rows(self):
        rows = [
            parse_transaction({
                "date": day, "description": merchant, "amount": "10.00",
                "type": "debit", "merchant": merchant,
                "payment_method": method, "account_label": account,
            }, index + 2)
            for index, (day, merchant, method, account) in enumerate((
                ("2025-01-02", "Acme", "ACH", "Main"),
                ("2025-02-05", "Acme", "card", "Savings"),
                ("2025-02-20", "Zeta", "card", "Main"),
            ))
        ]

        self.assertIn("contains 3 transactions", statement_profile_answer("How many total transactions are recorded?", rows))
        self.assertIn("2025-01-02 to 2025-02-20", statement_profile_answer("What is the date range?", rows))
        self.assertIn("2 unique months", statement_profile_answer("How many unique months are covered?", rows))
        self.assertIn("INR (₹)", statement_profile_answer("Which currency is used?", rows))
        self.assertIn("Main, Savings", statement_profile_answer("Which account labels are available?", rows))
        self.assertIn("ach, card", statement_profile_answer("Which payment methods are used?", rows))
        self.assertIn("Acme, 2 times", statement_profile_answer("Which merchant appears most frequently?", rows))

    def test_profile_count_answers_respect_metric_and_defer_scoped_questions(self):
        rows = generated_transactions()
        refund_count = sum(row.direction == "credit" and row.kind == "refund" for row in rows)
        outgoing_count = sum(row.direction == "debit" for row in rows)
        income_count = sum(row.direction == "credit" and row.kind in INCOME_KINDS for row in rows)

        self.assertEqual(
            statement_profile_answer("How many refund transactions are recorded?", rows),
            f"The statement contains {refund_count} refund transactions.",
        )
        self.assertEqual(
            statement_profile_answer("How many outgoing transactions appear?", rows),
            f"There are {outgoing_count} debit transactions.",
        )
        self.assertEqual(
            statement_profile_answer("How many salary or earnings deposits were recorded?", rows),
            f"The statement contains {income_count} recorded-income transactions.",
        )
        self.assertIsNone(
            statement_profile_answer("How many refund transactions were credited in January 2025?", rows)
        )
        self.assertIsNone(
            statement_profile_answer("How many outgoing transactions appear in January 2025?", rows)
        )

    def test_profile_lists_disclose_missing_fields_and_merge_merchant_case(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": "Purchase", "amount": "10.00",
                "type": "debit", "merchant": merchant,
                "payment_method": method, "account_label": account,
            }, index + 2)
            for index, (merchant, method, account) in enumerate((
                ("Acme", "ACH", "Main"),
                ("ACME", "", ""),
                ("", "card", "Savings"),
                ("Zeta", "cash", "MAIN"),
            ))
        ]

        merchant_answer = statement_profile_answer("Which merchant appears most frequently?", rows)
        self.assertIn("Most frequent recorded merchant(s): Acme, 2 times", merchant_answer)
        self.assertIn("1 transaction(s) have no merchant label", merchant_answer)
        self.assertIn("ranking is uncertain", merchant_answer)
        no_merchants = statement_profile_answer(
            "Which merchant appears most frequently?", [row for row in rows if not row.merchant]
        )
        self.assertIn("ranking cannot be determined", no_merchants)

        methods_answer = statement_profile_answer("Which payment methods are used?", rows)
        self.assertIn("Payment methods: ach, card, cash", methods_answer)
        self.assertIn("1 transaction(s) have no value for this field", methods_answer)

        accounts_answer = statement_profile_answer("Which account labels are available?", rows)
        self.assertIn("Account labels: Main, Savings", accounts_answer)
        self.assertIn("1 transaction(s) have no value for this field", accounts_answer)

    def test_generated_total_count_and_average_match_independent_sums(self):
        rows = generated_transactions()
        debits = [row for row in rows if row.direction == "debit" and row.kind != "internal_transfer"]
        expected = sum(row.amount_paise for row in debits)
        total = query(rows, "total", "spending")
        count = query(rows, "count", "spending")
        average = query(rows, "average", "spending")
        self.assertEqual(total["total_paise"], expected)
        self.assertEqual(count["count"], len(debits))
        self.assertEqual(average["total_paise"], expected)
        self.assertEqual(average["count"], len(debits))


    def test_generated_grouped_totals_and_min_max_match_independent_counter(self):
        rows = generated_transactions()
        expected = {}
        for row in rows:
            if row.direction == "debit" and row.kind != "internal_transfer":
                expected[row.category] = expected.get(row.category, 0) + row.amount_paise

        high = query(rows, "breakdown", group_by="category", limit=1)
        low = query(rows, "breakdown", group_by="category", rank_direction="lowest", limit=1)
        result_high = min(expected.items(), key=lambda item: (-item[1], item[0]))
        result_low = min(expected.items(), key=lambda item: (item[1], item[0]))
        self.assertEqual(high["groups"][0], {"label": result_high[0], "amount_paise": result_high[1]})
        self.assertEqual(low["groups"][0], {"label": result_low[0], "amount_paise": result_low[1]})

    def test_rankings_keep_cutoff_ties_and_explain_missing_times(self):
        rows = [
            parse_transaction({
                "date": day, "description": "Purchase", "amount": amount,
                "type": "debit", "transaction_kind": "purchase",
            }, index + 2)
            for index, (day, amount) in enumerate((
                ("2025-01-01", "20.00"),
                ("2025-01-02", "20.00"),
                ("2025-01-03", "10.00"),
            ))
        ]

        highest = query(rows, "breakdown", group_by="date", limit=1)
        lowest = query(rows, "breakdown", group_by="date", rank_direction="lowest", limit=1)
        self.assertEqual(highest["groups"], [
            {"label": "2025-01-01", "amount_paise": 2000},
            {"label": "2025-01-02", "amount_paise": 2000},
        ])
        self.assertEqual(lowest["groups"], [{"label": "2025-01-03", "amount_paise": 1000}])

        hourly = query(rows, "breakdown", group_by="hour")
        self.assertIn("no recorded times", hourly["answer"])


    def test_generated_monthly_comparison_uses_each_requested_period(self):
        rows = generated_transactions()
        month_a, month_b = "2025-01", "2025-02"
        sums = {
            month: sum(row.amount_paise for row in rows
                       if row.direction == "debit" and row.kind != "internal_transfer"
                       and row.date.strftime("%Y-%m") == month)
            for month in (month_a, month_b)
        }
        result = query(
            rows, "compare", scope={"month": month_a}, comparison={"month": month_b}
        )
        self.assertIn(f"₹{Decimal(sums[month_a]) / 100:,.2f}", result["answer"])
        self.assertIn(f"₹{Decimal(sums[month_b]) / 100:,.2f}", result["answer"])

    def test_net_spending_comparison_subtracts_refunds_in_both_periods(self):
        rows = [
            parse_transaction({
                "date": "2025-01-05", "description": "January purchase",
                "amount": "120.00", "type": "debit", "transaction_kind": "purchase",
            }, 2),
            parse_transaction({
                "date": "2025-01-10", "description": "January refund",
                "amount": "20.00", "type": "credit", "transaction_kind": "refund",
            }, 3),
            parse_transaction({
                "date": "2025-02-05", "description": "February purchase",
                "amount": "100.00", "type": "debit", "transaction_kind": "purchase",
            }, 4),
            parse_transaction({
                "date": "2025-02-10", "description": "February refund",
                "amount": "10.00", "type": "credit", "transaction_kind": "refund",
            }, 5),
        ]
        result = query(
            rows, "compare", "net_spending", scope={"month": "2025-01"},
            comparison={"month": "2025-02"},
        )
        self.assertEqual(result["amount_paise"], 10000)
        self.assertEqual(result["comparison_amount_paise"], 9000)
        self.assertIn("₹100.00", result["answer"])
        self.assertIn("₹90.00", result["answer"])

        question = "Compare net spending after refunds in January and February 2025."
        fast_plan = comparison_arguments(question.casefold(), ["2025-01", "2025-02"])
        self.assertEqual(fast_plan["metric"], "net_spending")
        grounded = ground_query(
            {"operation": "compare", "metric": "spending", "scope": {}, "comparison": {}},
            question.casefold(), question.casefold(), ["2025-01", "2025-02"],
        )
        self.assertEqual(grounded["operation"], "compare")
        self.assertEqual(grounded["metric"], "net_spending")
        self.assertEqual(grounded["scope"]["month"], "2025-01")
        self.assertEqual(grounded["comparison"]["month"], "2025-02")

    def test_operation_metric_matrix_rejects_undefined_combinations(self):
        metrics = {
            "spending", "income", "credits", "debits", "refunds",
            "net_spending", "transactions",
        }
        for operation, allowed in OPERATION_METRICS.items():
            self.assertLessEqual(allowed, metrics)
            for metric in metrics:
                spec = {"operation": operation, "metric": metric}
                if operation == "compare":
                    spec["comparison"] = {"month": "2025-01"}
                with self.subTest(operation=operation, metric=metric):
                    if metric in allowed:
                        StatementQuery.model_validate(spec)
                    else:
                        with self.assertRaises(ValueError):
                            StatementQuery.model_validate(spec)

    def test_transaction_scope_guard_declines_unobservable_financial_facts(self):
        examples = (
            "What is my net worth?",
            "How much tax do I owe?",
            "What are my investments worth?",
            "How much will I spend next month?",
        )
        for question in examples:
            with self.subTest(question=question):
                reason = unsupported_transaction_request(question)
                self.assertIsNotNone(reason)
                plan = ground_query(
                    {"operation": "total", "metric": "spending", "scope": {}},
                    question.casefold(), question.casefold(), ["2025-01"],
                )
                self.assertEqual(plan["operation"], "unsupported")

        self.assertIsNone(unsupported_transaction_request("How much tax did I pay?"))
        self.assertIsNone(unsupported_transaction_request("How much did I spend on investments?"))
        self.assertIsNone(unsupported_transaction_request("What was the value of my stock purchases?"))
        paraphrases = (
            "How wealthy am I?",
            "What tax liability do I have?",
            "What is the market price of my shares?",
            "Project next month's expenses.",
            "Can I afford a vacation?",
        )
        for question in paraphrases:
            with self.subTest(question=question):
                self.assertIsNotNone(unsupported_transaction_request(question))
        self.assertIsNotNone(
            unsupported_transaction_request("What about next month?", "How much did I spend this month?")
        )

    def test_list_query_limit_comes_from_question_or_safe_default(self):
        base_plan = {
            "operation": "list", "metric": "transactions", "scope": {},
            "limit": 10, "group_by": "transaction_kind", "rank_direction": "highest",
        }
        defaulted = ground_query(
            dict(base_plan), "list transactions at market one", "list transactions at market one",
            ["2025-01"], {"merchant": {"Market One"}},
        )
        self.assertEqual(defaulted["limit"], 5)

        requested = ground_query(
            dict(base_plan), "show three transactions at market one", "show three transactions at market one",
            ["2025-01"], {"merchant": {"Market One"}},
        )
        self.assertEqual(requested["limit"], 3)


    def test_generated_refunds_are_not_income_or_gross_spending(self):
        rows = generated_transactions()
        refunds = sum(row.amount_paise for row in rows if row.kind == "refund")
        income = sum(row.amount_paise for row in rows if row.direction == "credit" and row.kind in INCOME_KINDS)
        self.assertEqual(query(rows, "total", "refunds")["total_paise"], refunds)
        self.assertEqual(query(rows, "total", "income")["total_paise"], income)
        self.assertEqual(
            query(rows, "total", "spending")["total_paise"],
            sum(row.amount_paise for row in rows if row.direction == "debit" and row.kind != "internal_transfer"),
        )


    def test_invalid_transaction_values_are_rejected(self):
        invalid_rows = [
            {"date": "2025-02-30", "description": "x", "amount": "1.00", "type": "debit"},
            {"date": "01/02/2025", "description": "x", "amount": "1.00", "type": "debit"},
            {"date": "2025-01-01", "description": "x", "amount": "0", "type": "debit"},
            {"date": "2025-01-01", "description": "x", "amount": "1.001", "type": "debit"},
            {"date": "2025-01-01", "description": "x", "amount": "1.00", "type": "unknown"},
            {"date": "2025-01-01", "description": "x", "amount": "1.00", "type": "debit", "currency": "USD"},
        ]
        for row in invalid_rows:
            with self.subTest(row=row), self.assertRaises(StatementError):
                parse_transaction(row, 2)

    def test_signed_amount_csv_infers_direction_and_rejects_conflicts(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as folder:
            path = Path(folder) / "signed.csv"
            path.write_text(
                "Posting Date,Particulars,Signed Amount\n"
                "2025-01-01,Payroll,100.00\n"
                "2025-01-02,Purchase,-12.34\n",
                encoding="utf-8",
            )
            rows = read_statement(path)
        self.assertEqual([row.direction for row in rows], ["credit", "debit"])
        self.assertEqual([row.amount_paise for row in rows], [10000, 1234])

        with TemporaryDirectory() as folder:
            path = Path(folder) / "conflict.csv"
            path.write_text(
                "date,description,amount,type\n2025-01-01,Purchase,-12.34,credit\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(StatementError, "conflicts"):
                read_statement(path)

        with TemporaryDirectory() as folder:
            path = Path(folder) / "unsigned.csv"
            path.write_text(
                "date,description,amount\n2025-01-01,Unknown direction,12.34\n",
                encoding="utf-8",
            )
            with self.assertRaises(StatementError):
                read_statement(path)


    def test_custom_payment_method_and_transaction_kind_are_queryable(self):
        row = parse_transaction({
            "date": "2025-01-01",
            "description": "Monthly plan",
            "amount": "123.45",
            "type": "debit",
            "payment_method": "ACH",
            "transaction_kind": "Installment Payment",
        }, 2)
        result = query(
            [row], "total", "spending",
            scope={"payment_method": "ACH", "transaction_kind": "Installment Payment"},
        )
        self.assertEqual(row.payment_method, "ach")
        self.assertEqual(row.kind, "installment payment")
        self.assertEqual(result["total_paise"], 12345)

    def test_duplicate_query_flags_likely_repeats_not_same_price_purchases(self):
        rows = []
        examples = (
            ("Cafe purchase", "R-1", "12:00:00", "purchase"),
            ("Cafe purchase", "R-1", "12:00:00", "purchase"),
            ("Cafe purchase", "R-2", "18:00:00", "purchase"),
            ("Book shop purchase", "", "15:00:00", "purchase"),
            ("Book shop purchase", "", "15:00:00", "purchase"),
            ("Book shop purchase", "", "16:00:00", "purchase"),
            ("Transfer to savings", "", "15:00:00", "internal_transfer"),
            ("Transfer to savings", "", "15:00:00", "internal_transfer"),
        )
        for index, (description, reference, time, kind) in enumerate(examples):
            rows.append(parse_transaction({
                "date": "2025-01-10", "description": description, "amount": "100.00",
                "type": "debit", "reference": reference, "transaction_time": time,
                "merchant": description.split()[0], "payment_method": "card",
                "transaction_kind": kind,
            }, index + 2))

        answer = query(rows, "duplicates")["answer"]

        self.assertIn("2 possible duplicate groups", answer)
        self.assertIn("lines 2, 3", answer)
        self.assertIn("lines 5, 6", answer)
        self.assertNotIn("lines 4", answer)
        self.assertNotIn("lines 8, 9", answer)

    def test_duplicate_intent_uses_the_spending_metric(self):
        question = "Were there any duplicate charges in this statement?"
        grounded = ground_query(
            {"operation": "duplicates", "metric": "transactions", "scope": {}},
            question.casefold(), question.casefold(), ["2025-01"],
        )
        self.assertEqual(grounded["metric"], "spending")


    def test_missing_categories_are_reported_instead_of_assigned_zero_comparison(self):
        rows = generated_transactions()
        answer = statement_profile_answer("am I spending more on groceries or rent?", rows)
        self.assertIsNotNone(answer)
        self.assertIn("Rent is not a defined category", answer)
        self.assertIn("Should I compare", answer)

    def test_sample_grocery_vs_entertainment_question_clarifies_missing_category(self):
        sample = Path(__file__).resolve().parents[1] / "Dataset" / "sample_transactions.csv"
        rows = read_statement(sample)

        answer = statement_profile_answer("Am I spending more on groceries or entertainment?", rows)

        self.assertIn("Groceries: ₹3,416.25", answer)
        self.assertIn("Entertainment is not a defined category", answer)
        self.assertIn("Recorded categories", answer)
        self.assertIn("Should I compare", answer)

    def test_food_alias_clarifies_when_grocery_and_dining_both_exist(self):
        sample = Path(__file__).resolve().parents[1] / "Dataset" / "sample_transactions.csv"
        rows = read_statement(sample)
        comparison = statement_profile_answer(
            "Am I spending more on groceries or food?", rows,
        )
        self.assertIn("both Groceries and Dining", comparison)
        self.assertIn("Which category do you mean", comparison)

        question = "How much did I spend on food?"
        grounded = ground_query(
            {
                "operation": "total", "metric": "spending",
                "scope": {"category": "Dining"},
            },
            question.casefold(), question.casefold(), ["2026-09", "2026-10", "2026-11"],
            {"category": {"Groceries", "Dining", "Shopping"}},
        )
        self.assertEqual(grounded["operation"], "clarify")
        self.assertIn("could refer to either", grounded["clarification"])

    def test_same_value_in_two_csv_fields_requires_a_field_choice(self):
        values = {
            "category": {"UPI"},
            "payment_method": {"upi"},
            "merchant": set(), "account": set(), "transaction_kind": set(), "reference": set(),
        }
        question = "How much did I spend on UPI?"
        grounded = ground_query(
            {"operation": "total", "metric": "spending", "scope": {"category": "UPI"}},
            question.casefold(), question.casefold(), ["2025-01"], values,
        )
        self.assertEqual(grounded["operation"], "clarify")
        self.assertIn("category and a payment method", grounded["clarification"])

    def test_explicit_field_cue_resolves_same_value_collision(self):
        values = {
            "category": {"UPI"}, "payment_method": {"upi"},
            "merchant": set(), "account": set(), "transaction_kind": set(), "reference": set(),
        }
        cases = (
            ("How much did I spend on UPI category?", {"category": "UPI"}),
            ("How much did I spend by UPI?", {"payment_method": "upi"}),
        )
        for question, expected_scope in cases:
            with self.subTest(question=question):
                grounded = ground_query(
                    {"operation": "total", "metric": "spending", "scope": {"category": "UPI"}},
                    question.casefold(), question.casefold(), ["2025-01"], values,
                )
                self.assertEqual(grounded["operation"], "total")
                for field, value in expected_scope.items():
                    self.assertEqual(grounded["scope"].get(field), value)

    def test_merchant_and_account_collision_clarifies_unless_account_is_named(self):
        values = {
            "category": set(), "payment_method": set(),
            "merchant": {"Main"}, "account": {"Main"},
            "transaction_kind": set(), "reference": set(),
        }
        question = "How much did I spend from Main?"
        grounded = ground_query(
            {"operation": "total", "metric": "spending", "scope": {"merchant": "Main"}},
            question.casefold(), question.casefold(), ["2025-01"], values,
        )
        self.assertEqual(grounded["operation"], "clarify")
        self.assertIn("merchant and an account", grounded["clarification"])

        question = "How much did I spend from Main account?"
        grounded = ground_query(
            {"operation": "total", "metric": "spending", "scope": {"merchant": "Main"}},
            question.casefold(), question.casefold(), ["2025-01"], values,
        )
        self.assertEqual(grounded["operation"], "total")
        self.assertEqual(grounded["scope"].get("account"), "Main")
        self.assertNotIn("merchant", grounded["scope"])

    def test_from_merchant_and_between_amount_are_not_misread_as_date_ranges(self):
        self.assertIsNone(total_arguments("how much did i spend from shop one", ["2025-01"]))
        self.assertIsNone(total_arguments("how much did i spend between 100 and 200", ["2025-01"]))
        with self.assertRaises(PeriodError):
            total_arguments(
                "how much did i spend from 2026-02-31 to 2026-03-01", ["2026-03"],
            )

    def test_category_comparison_discloses_uncategorized_and_untyped_debits(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": description, "amount": amount,
                "type": "debit", "category": category, "transaction_kind": kind,
            }, index + 2)
            for index, (description, amount, category, kind) in enumerate((
                ("Grocery shop", "50.00", "Groceries", "purchase"),
                ("Restaurant bill", "30.00", "Dining", "purchase"),
                ("Unknown payment", "75.00", "", "purchase"),
            ))
        ]
        answer = statement_profile_answer("Am I spending more on groceries or dining?", rows)

        self.assertIn("Among categorized transactions", answer)
        self.assertIn("₹75.00", answer)
        self.assertIn("final comparison is uncertain", answer)

        blank_kind = [parse_transaction({
            "date": "2025-01-01", "description": "Grocery shop", "amount": "20.00",
            "type": "debit", "category": "Groceries", "transaction_kind": "",
        }, 2)]
        answer = statement_profile_answer("Am I spending more on groceries or dining?", blank_kind)
        self.assertIn("no transaction_kind", answer)
        self.assertIn("unmarked transfers may be included", answer)

    def test_category_totals_disclose_inferred_and_uncategorized_rows(self):
        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": description, "amount": amount,
                "type": "debit", "category": category, "transaction_kind": "purchase",
            }, index + 2)
            for index, (description, amount, category) in enumerate((
                ("Grocery shop", "100.00", "Groceries"),
                ("Cafe Corner purchase", "25.00", ""),
                ("Unknown purchase", "75.00", ""),
            ))
        ]

        breakdown = query(rows, "breakdown", group_by="category")
        self.assertIn("inferred from merchant or description text", breakdown["answer"])
        self.assertIn("Dining ₹25.00", breakdown["answer"])
        self.assertIn("remain Uncategorized", breakdown["answer"])
        self.assertIn("₹75.00", breakdown["answer"])

        dining_total = query(rows, "total", scope={"category": "Dining"})
        self.assertEqual(dining_total["total_paise"], 2500)
        self.assertIn("inferred from merchant or description text", dining_total["answer"])

        comparison = statement_profile_answer(
            "Am I spending more on groceries or dining?", rows,
        )
        self.assertIn("inferred from merchant or description text", comparison)
        self.assertIn("final comparison is uncertain", comparison)

    def test_savings_answer_recognizes_an_outgoing_transfer_without_double_counting(self):
        outgoing_only = [parse_transaction({
            "date": "2025-01-15", "description": "Transfer to savings account",
            "amount": "200.00", "type": "debit", "account_label": "Main",
            "transaction_kind": "internal_transfer",
        }, 2)]
        answer = statement_profile_answer("Did I save any money in January 2025?", outgoing_only)
        self.assertIn("Yes", answer)
        self.assertIn("₹200.00", answer)

        both_sides = [
            parse_transaction({
                "date": "2025-01-15", "description": description, "amount": "200.00",
                "type": direction, "account_label": account,
                "transaction_kind": "internal_transfer",
            }, index + 2)
            for index, (description, direction, account) in enumerate((
                ("Transfer to savings account", "debit", "Main"),
                ("Transfer from main account", "credit", "Savings"),
            ))
        ]
        answer = statement_profile_answer("Did I save any money in January 2025?", both_sides)
        self.assertIn("1 transfer(s)", answer)
        self.assertIn("₹200.00", answer)

        sample = Path(__file__).resolve().parents[1] / "Dataset" / "sample_transactions.csv"
        sample_answer = statement_profile_answer(
            "Did I save any money during November?", read_statement(sample)
        )
        self.assertIn("1 transfer(s)", sample_answer)
        self.assertIn("₹2,000.00", sample_answer)
        self.assertIsNone(statement_profile_answer(
            "How much did I spend at Transfer to own savings by bank transfer in November 2026?",
            read_statement(sample),
        ))


    def test_empty_query_results_are_explicit(self):
        rows = generated_transactions()
        result = query(rows, "total", scope={"month": "2035-01"})
        self.assertIn("No matching transactions", result["answer"])
