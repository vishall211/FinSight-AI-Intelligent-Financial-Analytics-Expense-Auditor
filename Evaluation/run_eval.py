"""Publish and run the curated deterministic evaluation in Langfuse."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv
from langfuse import Evaluation, get_client

from src.agent.query_engine import StatementQuery, query_statement_rows
from src.config import PROJECT_DIR
from src.transactions import read_statement


EVAL_DIR = Path(__file__).resolve().parent
DATASET_NAME = "finsight-sample-statement-v1"


def load_cases() -> list[dict]:
    dataset = json.loads((EVAL_DIR / "dataset.json").read_text(encoding="utf-8"))
    return dataset["cases"]


def ensure_dataset(client, cases: list[dict]):
    try:
        dataset = client.get_dataset(DATASET_NAME)
    except Exception as error:
        if getattr(error, "status_code", None) != 404:
            raise
        client.create_dataset(
            name=DATASET_NAME,
            description="12 curated questions and exact results for the synthetic FinSight sample.",
        )
        dataset = client.get_dataset(DATASET_NAME)

    for case in cases:
        client.create_dataset_item(
            dataset_name=DATASET_NAME,
            id=case["id"],
            input={"question": case["question"], "query": case["query"]},
            expected_output=case["expected"],
            metadata={"source": "synthetic_sample", "check": "deterministic_query"},
        )
    return client.get_dataset(DATASET_NAME)


def main() -> int:
    load_dotenv(PROJECT_DIR / ".env", override=False)
    cases = load_cases()
    client = get_client()
    if not client.auth_check():
        print("Langfuse authentication failed. Check the project keys and host in .env.", file=sys.stderr)
        return 1

    statement_path = PROJECT_DIR / "Dataset" / "sample_transactions.csv"
    transactions = read_statement(statement_path)
    dataset = ensure_dataset(client, cases)

    def run_query(*, item, **_kwargs):
        query = StatementQuery.model_validate(item.input["query"])
        return query_statement_rows(transactions, query)

    def exact_result(*, output, expected_output=None, **_kwargs):
        expected = expected_output or {}
        checks = expected.items()
        mismatches = [
            f"{field}: expected {wanted!r}, got {output.get(field)!r}"
            for field, wanted in checks
            if field == "answer_contains" and wanted not in output.get("answer", "")
            or field != "answer_contains" and output.get(field) != wanted
        ]
        total_fields = len(expected)
        accuracy = (total_fields - len(mismatches)) / total_fields if total_fields else 0.0
        return [Evaluation(
            name="exact_result_match",
            value=1.0 if not mismatches else 0.0,
            comment="All expected result fields matched." if not mismatches else "; ".join(mismatches),
        ), Evaluation(
            name="field_accuracy",
            value=accuracy,
            comment=f"{total_fields - len(mismatches)}/{total_fields} expected fields matched.",
        )]

    result = client.run_experiment(
        name="FinSight deterministic query checks",
        description=(
            "Runs each curated query plan against the bundled synthetic CSV and scores exact "
            "numeric and grouped results. This evaluates calculations after query planning."
        ),
        data=dataset.items,
        task=run_query,
        evaluators=[exact_result],
        max_concurrency=1,
    )
    print(result.format())
    if result.experiment_url:
        print(f"Langfuse experiment: {result.experiment_url}")
    passed = sum(
        1 for item in result.item_results
        if any(getattr(score, "name", "") == "exact_result_match" and getattr(score, "value", 0) == 1
               for score in item.evaluations)
    )
    print(f"Exact result matches: {passed}/{len(result.item_results)}")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
