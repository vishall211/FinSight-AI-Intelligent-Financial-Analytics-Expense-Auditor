"""Test generated financial calculations and flexible CSV ingestion."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Evaluation.run_query_checks import (  # noqa: E402
    check_import_edge_cases,
    check_generated_model_case_coverage,
    _answer_fragments,
    check_minimal_csv_behavior,
    check_query_calculations,
    check_statement_calculations,
    check_question_grounding,
    minimal_csv_transactions,
    generated_transactions,
    generated_model_cases,
)


class QueryEvaluationTests(unittest.TestCase):
    def test_generated_model_batch_always_includes_filtered_rankings(self):
        rows = generated_transactions(seed=4172026, count=500)
        cases = generated_model_cases(rows, count=12)
        ranked = [case for case in cases if case["operation"] == "breakdown"]
        self.assertTrue(any(
            case["group_by"] == "merchant"
            and "payment_method" in json.loads(case["scope_json"])
            and "month" in json.loads(case["scope_json"])
            for case in ranked
        ))
        self.assertTrue(any(
            case["limit"] == "3"
            and "amount" in json.loads(case["scope_json"])
            and "start_date" in json.loads(case["scope_json"])
            and "payment_method" in json.loads(case["scope_json"])
            for case in ranked
        ))
        multi_filter_cases = [
            case for case in cases
            if case["operation"] == "clarify"
            and " or " in case["question"].casefold()
        ]
        self.assertTrue(any(" spend on " in case["question"].casefold() for case in multi_filter_cases))
        self.assertTrue(any(" spend at " in case["question"].casefold() for case in multi_filter_cases))
        self.assertTrue(any(" using " in case["question"].casefold() for case in multi_filter_cases))
        self.assertTrue(any("reference " in case["question"].casefold() for case in multi_filter_cases))

    def test_generated_agent_oracle_checks_average_not_total(self):
        fragments = _answer_fragments(
            {"operation": "average"},
            {"answer": "Average total debits per transaction (whole statement): ₹1,188.17.",
             "total_paise": 9505383},
        )
        self.assertEqual(fragments, ["₹1,188.17"])

    def test_generated_agent_oracle_checks_empty_total(self):
        fragments = _answer_fragments(
            {"operation": "total"},
            {"answer": "No matching transactions for month: 2025-04 (total credits).", "count": 0},
        )
        self.assertEqual(fragments, ["No matching transactions for month: 2025-04 (total credits)."])

    def test_generated_financial_query_cases(self):
        rows = generated_transactions(seed=4172026, count=500)
        results = (
            check_query_calculations(rows)
            + check_question_grounding(rows)
            + check_generated_model_case_coverage(rows)
        )
        failures = [result for result in results if not result.passed]
        self.assertFalse(failures, failures)


    def test_generated_import_edge_cases(self):
        failures = [result for result in check_import_edge_cases() if not result.passed]
        self.assertFalse(failures, failures)

    def test_four_column_csv_answers_and_discloses_missing_fields(self):
        rows = minimal_csv_transactions()
        failures = [result for result in check_minimal_csv_behavior(rows) if not result.passed]
        self.assertFalse(failures, failures)

    def test_uploaded_statement_checks_handle_credit_only_data(self):
        from src.transactions import parse_transaction

        rows = [
            parse_transaction({
                "date": "2025-01-01", "description": "Payroll",
                "amount": "1000.00", "type": "credit",
            }, 2),
            parse_transaction({
                "date": "2025-01-02", "description": "Interest credit",
                "amount": "5.00", "type": "credit",
            }, 3),
        ]
        failures = [result for result in check_statement_calculations(rows) if not result.passed]
        self.assertFalse(failures, failures)
