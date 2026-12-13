import re
from collections import Counter, defaultdict
from itertools import combinations

from .transactions import Transaction


CATEGORY_RULES = {
    "Groceries": r"grocer(?:y|ies)|supermarket|produce",
    "Dining": r"cafe|café|coffee|dinner|restaurant|tiffin|takeaway",
    "Transport": r"metro|fuel|petrol|diesel|parking|toll|taxi|bus|train",
    "Subscriptions": r"subscription|streaming",
    "Utilities": r"electricity|water bill|broadband|internet bill",
    "Shopping": r"books?|clothing|electronics",
}


def format_amount(paise: int) -> str:
    rupees, remainder = divmod(paise, 100)
    return f"{rupees}.{remainder:02d}"


def spending_category(transaction: Transaction) -> str:
    if transaction.kind == "fee":
        return "Fees"
    for label in (transaction.merchant, transaction.description):
        for category, terms in CATEGORY_RULES.items():
            if re.search(rf"\b(?:{terms})\b", label, re.IGNORECASE):
                return category
    return "Uncategorized"


def summarize(transactions: list[Transaction]) -> dict:
    amounts = dict.fromkeys(("raw_debits", "raw_credits", "gross_spending", "income", "unclassified_credits"), 0)
    categories = Counter()
    merchants = Counter()
    payment_methods = Counter()

    for transaction in transactions:
        amount = transaction.amount_paise
        if transaction.direction == "credit":
            amounts["raw_credits"] += amount
            if transaction.kind == "income":
                amounts["income"] += amount
            elif transaction.kind in {"", "other"}:
                amounts["unclassified_credits"] += amount
            continue
        amounts["raw_debits"] += amount
        if transaction.kind == "internal_transfer":
            continue
        amounts["gross_spending"] += amount
        categories[spending_category(transaction)] += amount
        merchants[transaction.merchant or "Unspecified"] += amount
        payment_methods[transaction.payment_method or "unspecified"] += amount

    return {
        **{name: format_amount(amount) for name, amount in amounts.items()},
        "by_category": formatted_totals(categories),
        "by_merchant": formatted_totals(merchants),
        "by_payment_method": formatted_totals(payment_methods),
    }


def formatted_totals(amounts: Counter) -> dict[str, str]:
    return {name: format_amount(amount) for name, amount in sorted(amounts.items())}


def normalized_label(value: str) -> str:
    return " ".join(value.casefold().split())


def known_conflict(first: str, second: str) -> bool:
    return bool(first and second and first != second)


def duplicate_candidates(transactions: list[Transaction]) -> list[dict]:
    by_reference = defaultdict(list)
    by_date_and_amount = defaultdict(list)
    for transaction in transactions:
        if transaction.direction != "debit":
            continue
        if transaction.kind in {"internal_transfer", "refund", "reversal"}:
            continue
        key = (transaction.date, transaction.amount_paise)
        by_date_and_amount[key].append(transaction)
        if transaction.reference:
            account = normalized_label(transaction.account_label)
            by_reference[(*key, transaction.reference, account)].append(transaction)

    candidates = [
        duplicate_entry(group, "Same date, amount, and transaction reference.")
        for group in by_reference.values()
        if len(group) > 1
    ]
    for group in by_date_and_amount.values():
        for first, second in combinations(group, 2):
            first_account = normalized_label(first.account_label)
            second_account = normalized_label(second.account_label)
            if known_conflict(first_account, second_account):
                continue
            if first.reference and second.reference:
                if first.reference == second.reference and first_account != second_account:
                    reason = "Same date, amount, and reference, with an account label missing."
                    candidates.append(duplicate_entry([first, second], reason))
                continue
            if known_conflict(first.transaction_time, second.transaction_time):
                continue
            if known_conflict(first.payment_method, second.payment_method):
                continue
            first_merchant = normalized_label(first.merchant)
            second_merchant = normalized_label(second.merchant)
            if known_conflict(first_merchant, second_merchant):
                continue
            same_merchant = bool(first_merchant and first_merchant == second_merchant)
            same_description = normalized_label(first.description) == normalized_label(second.description)
            if same_merchant or same_description:
                match = "merchant" if same_merchant else "description"
                reason = f"Same date, amount, and {match}, with a reference missing."
                candidates.append(duplicate_entry([first, second], reason))

    return sorted(candidates, key=lambda candidate: candidate["lines"])


def duplicate_entry(group: list[Transaction], reason: str) -> dict:
    return {
        "lines": [transaction.line for transaction in group],
        "date": group[0].date.isoformat(),
        "amount": format_amount(group[0].amount_paise),
        "descriptions": [transaction.description for transaction in group],
        "reason": reason,
    }


def refund_and_reversal_rows(transactions: list[Transaction]) -> list[dict]:
    purchases = defaultdict(list)
    for transaction in transactions:
        if transaction.direction == "debit" and transaction.reference and transaction.kind in {"", "purchase"}:
            purchases[transaction.reference].append(transaction)

    adjustments = []
    for transaction in transactions:
        if transaction.kind not in {"refund", "reversal"}:
            continue
        account = normalized_label(transaction.account_label)
        matches = [
            purchase
            for purchase in purchases.get(transaction.related_reference, [])
            if purchase.date <= transaction.date
            and not known_conflict(normalized_label(purchase.account_label), account)
        ]
        adjustments.append({
            "line": transaction.line,
            "kind": transaction.kind,
            "type": transaction.direction,
            "amount": format_amount(transaction.amount_paise),
            "related_reference": transaction.related_reference or None,
            "original_line": matches[0].line if len(matches) == 1 else None,
        })
    return adjustments


def build_report(transactions: list[Transaction]) -> dict:
    by_month = defaultdict(list)
    for transaction in transactions:
        month = transaction.date.isoformat()[:7]
        by_month[month].append(transaction)
    return {
        "currency": "INR",
        "transaction_count": len(transactions),
        "totals": summarize(transactions),
        "months": {month: summarize(rows) for month, rows in sorted(by_month.items())},
        "duplicate_candidates": duplicate_candidates(transactions),
        "refunds_and_reversals": refund_and_reversal_rows(transactions),
    }
