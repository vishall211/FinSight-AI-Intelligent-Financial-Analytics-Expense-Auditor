"""Run the curated, deterministic checks for the sample statement."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent.statement_query import StatementQuery, query_statement_rows
from src.transactions import read_statement


EVAL_DIR = Path(__file__).resolve().parent


def main() -> int:
    dataset = json.loads((EVAL_DIR / "dataset.json").read_text(encoding="utf-8"))
    statement_path = (EVAL_DIR / dataset["statement"]).resolve()
    transactions = read_statement(statement_path)
    failures = []

    for case in dataset["cases"]:
        result = query_statement_rows(transactions, StatementQuery.model_validate(case["query"]))
        for field, expected in case["expected"].items():
            if field == "answer_contains":
                actual = result.get("answer", "")
                if expected not in actual:
                    failures.append((case["id"], field, expected, actual))
                    print(f"FAIL {case['id']} · answer should contain {expected!r}")
                continue
            actual = result.get(field)
            if actual != expected:
                failures.append((case["id"], field, expected, actual))
                print(f"FAIL {case['id']} · {field}: expected {expected!r}, got {actual!r}")
        if not any(failure[0] == case["id"] for failure in failures):
            print(f"PASS {case['id']}")

    passed = len(dataset["cases"]) - len({failure[0] for failure in failures})
    print(f"\n{passed}/{len(dataset['cases'])} cases passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
