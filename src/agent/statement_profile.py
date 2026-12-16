import re
from collections import Counter, defaultdict
from dataclasses import astuple
from decimal import Decimal

from ..audit import (
    CATEGORY_RULES,
    KNOWN_CREDIT_KINDS,
    inferred_category_note,
    is_income_kind,
    spending_category,
)
from ..transactions import Transaction
from .query_planner import DATE_CUE, FILTER_ALIASES, MONTHS, ambiguous_food_category, explicit_months


def statement_profile_answer(
    question: str, transactions: list[Transaction], previous_answer: str = ""
) -> str | None:
    """Answer simple questions about fields and coverage in the loaded statement."""
    words = " ".join(question.casefold().split())

    comparison = _category_comparison_answer(words, transactions)
    if comparison is not None:
        return comparison

    if re.search(r"\b(currency|currencies)\b", words):
        return "The statement uses INR (₹)."

    if re.search(r"\b(balance|available funds|current funds)\b", words):
        return (
            "This CSV contains transactions but no opening balance. "
            "I can’t determine the current account balance from these rows alone."
        )

    if re.search(r"\brefunds?\b", words) and re.search(r"\b(income|earnings?|salary)\b", words):
        if re.search(r"\b(should|can|do|does)\b", words):
            return "No. A refund returns money from an earlier purchase, so classify it as a refund, not regular income."

    if re.search(r"\b(date range|date span|period covered|coverage period)\b", words):
        dates = [row.date for row in transactions]
        return f"The statement covers {min(dates).isoformat()} to {max(dates).isoformat()}."

    if re.search(r"\b(unique|distinct) months?\b|\bmonths? covered\b", words):
        months = sorted({row.date.strftime("%Y-%m") for row in transactions})
        return f"The statement covers {len(months)} unique months: {', '.join(months)}."

    if re.search(r"\b(account labels?|accounts?)\b", words) and re.search(r"\b(available|used|which|what|list)\b", words):
        labels = _unique_labels(row.account_label for row in transactions if row.account_label)
        missing = sum(not row.account_label for row in transactions)
        return _list_answer("Account labels", labels, missing)

    if re.search(r"\b(payment methods?|ways? (?:of )?paying)\b", words) and re.search(
        r"\b(available|used|which|what|list)\b", words
    ):
        methods = sorted({row.payment_method for row in transactions if row.payment_method}, key=str.casefold)
        missing = sum(not row.payment_method for row in transactions)
        return _list_answer("Payment methods", methods, missing)

    count_question = re.search(r"\b(how many|number of|count of)\b", words)
    scoped_count = DATE_CUE.search(words) or re.search(
        r"\b(?:at|by|via|using|through|over|under|above|below|between|from|on)\b", words
    )
    if count_question and not scoped_count:
        if re.search(r"\brefunds?\b|\brefunded\b", words):
            count = sum(row.direction == "credit" and row.kind == "refund" for row in transactions)
            return f"The statement contains {count} refund transactions."
        if re.search(r"\b(income|salary|earnings?|payroll|wages?)\b", words):
            count = sum(row.direction == "credit" and is_income_kind(row.kind) for row in transactions)
            return f"The statement contains {count} recorded-income transactions."
        if re.search(r"\b(debits?|money out|outgoing|paid out|went out)\b", words):
            count = sum(row.direction == "debit" for row in transactions)
            return f"There are {count} debit transactions."
        if re.search(r"\b(credits?|credited|money in|incoming|deposits?)\b", words):
            count = sum(row.direction == "credit" for row in transactions)
            return f"There are {count} credit transactions."
        if re.search(r"\btransactions?\b", words):
            return f"The statement contains {len(transactions)} transactions."

    if re.search(r"\b(monthly salary|salary per month|average monthly income)\b", words):
        income_by_month = defaultdict(int)
        for row in transactions:
            if row.direction == "credit" and is_income_kind(row.kind):
                income_by_month[row.date.strftime("%Y-%m")] += row.amount_paise
        unclassified_credits = [
            row for row in transactions
            if row.direction == "credit" and row.kind not in KNOWN_CREDIT_KINDS
        ]
        uncertainty = ""
        if unclassified_credits:
            amount = sum(row.amount_paise for row in unclassified_credits)
            uncertainty = (
                f" The statement also has {len(unclassified_credits)} credit(s) totaling "
                f"₹{Decimal(amount) / 100:,.2f} with blank or unfamiliar transaction_kind labels; "
                "they could include earnings."
            )
        if not income_by_month:
            return "No transactions are classified as income in this statement." + uncertainty
        total_paise = sum(income_by_month.values())
        average = Decimal(total_paise) / len(income_by_month) / 100
        return (
            f"Recorded income averages ₹{average:,.2f} per month across "
            f"{len(income_by_month)} month(s). Monthly totals: "
            + ", ".join(
                f"{month} ₹{Decimal(amount) / 100:,.2f}"
                for month, amount in sorted(income_by_month.items())
            )
            + "."
            + uncertainty
        )

    savings_question = re.search(r"\b(?:did i|have i|how much).{0,40}\b(?:save|saved|savings)\b", words)
    asks_about_transactions = re.search(
        r"\b(?:spend|spent|spending|expense|expenses|transaction|transactions|payment|payments|"
        r"merchant|reference|debit|credit|at|via|by)\b",
        words,
    )
    if savings_question and not asks_about_transactions:
        available_months = sorted({row.date.strftime("%Y-%m") for row in transactions})
        requested_months = explicit_months(words)
        if not requested_months:
            month_number = next(
                (index for index, month in enumerate(MONTHS, 1) if re.search(rf"\b{month}\b", words)),
                None,
            )
            if month_number:
                matches = [month for month in available_months if month.endswith(f"-{month_number:02d}")]
                if len(matches) > 1:
                    return f"Which year did you mean for {MONTHS[month_number - 1].title()}?"
                if not matches:
                    return f"No {MONTHS[month_number - 1].title()} transactions are recorded in this statement."
                requested_months = matches
        elif not any(month in available_months for month in requested_months):
            return f"No transactions are recorded for {', '.join(requested_months)}."
        scoped_rows = [
            row for row in transactions
            if not requested_months or row.date.strftime("%Y-%m") in requested_months
        ]
        savings_credits = [
            row for row in scoped_rows
            if row.direction == "credit" and row.kind == "internal_transfer"
            and "saving" in row.account_label.casefold()
        ]
        savings_debits = [
            row for row in scoped_rows
            if row.direction == "debit" and row.kind == "internal_transfer"
            and re.search(r"\b(?:to|into|toward|towards)\b.{0,40}\bsavings?\b", row.description, re.I)
        ]
        paired_credit_lines = set()
        unpaired_savings_debits = []
        for debit in savings_debits:
            matching_credit = next((
                credit for credit in savings_credits
                if credit.line not in paired_credit_lines
                and credit.date == debit.date
                and credit.amount_paise == debit.amount_paise
            ), None)
            if matching_credit:
                paired_credit_lines.add(matching_credit.line)
            else:
                unpaired_savings_debits.append(debit)
        savings_transfers = [*savings_credits, *unpaired_savings_debits]
        transferred = sum(row.amount_paise for row in savings_transfers)
        cash_surplus = sum(
            row.amount_paise if row.direction == "credit" else -row.amount_paise
            for row in scoped_rows if row.kind != "internal_transfer"
        )
        period = f" in {requested_months[0]}" if len(requested_months) == 1 else ""
        if savings_transfers:
            answer = f"Yes. The statement records {len(savings_transfers)} transfer(s) totaling ₹{Decimal(transferred) / 100:,.2f} into an account labeled Savings{period}."
        else:
            answer = f"No transfer into an account labeled Savings is explicitly recorded{period}."
        answer += (
            f" Recorded non-transfer cash flow was a surplus of ₹{Decimal(cash_surplus) / 100:,.2f}; "
            "that does not confirm the change in your savings balance."
        )
        return answer

    if re.search(r"\bmerchant\b", words) and re.search(
        r"\b(most frequently|appears most|appeared most|most often|most common)\b", words
    ):
        merchant_rows = [row for row in transactions if row.merchant.strip()]
        missing = len(transactions) - len(merchant_rows)
        merchant_names = {}
        merchants = Counter()
        for row in merchant_rows:
            key = row.merchant.strip().casefold()
            merchant_names.setdefault(key, row.merchant.strip())
            merchants[key] += 1
        if not merchants:
            return (
                f"The statement has no merchant values to compare. {missing} transaction(s) "
                "have no merchant label, so a merchant frequency ranking cannot be determined."
            )
        highest = max(merchants.values())
        names = sorted(
            (merchant_names[key] for key, count in merchants.items() if count == highest),
            key=str.casefold,
        )
        joined = ", ".join(names)
        times = "time" if highest == 1 else "times"
        if missing:
            return (
                f"Most frequent recorded merchant(s): {joined}, {highest} {times} each. "
                f"{missing} transaction(s) have no merchant label, so the full-statement ranking is uncertain."
            )
        return f"Most frequent merchant(s): {joined}, {highest} {times} each."

    if re.search(r"\bafter removing\b", words) and re.search(r"\bexact duplicates?\b", words):
        records = defaultdict(list)
        for row in transactions:
            records[astuple(row)[1:]].append(row.line)
        duplicate_groups = [lines for lines in records.values() if len(lines) > 1]
        removed = sum(len(lines) - 1 for lines in duplicate_groups)
        answer = f"{len(transactions) - removed} records remain after removing {removed} exact duplicate record(s)."
        if duplicate_groups:
            locations = "; ".join(", ".join(map(str, sorted(lines))) for lines in duplicate_groups)
            answer += f" Duplicate rows: lines {locations}."
        return answer

    if re.search(r"\bmissing\b", words) and re.search(r"\b(fields?|columns?|information)\b", words):
        selected = []
        line_numbers = re.findall(r"\bline(?:s)?\s+([0-9]+(?:\s*,\s*[0-9]+)*)", words)
        if line_numbers:
            wanted = {int(number) for number in re.findall(r"[0-9]+", line_numbers[-1])}
            selected = [row for row in transactions if row.line in wanted]
        else:
            date_match = re.search(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b", words)
            if date_match:
                selected = [row for row in transactions if row.date.isoformat() == date_match[0]]
            else:
                previous_lines = re.findall(
                    r"\blines?\s+([0-9]+(?:\s*,\s*[0-9]+)*)", previous_answer.casefold()
                )
                if previous_lines:
                    wanted = {int(number) for number in re.findall(r"[0-9]+", previous_lines[-1])}
                    selected = [row for row in transactions if row.line in wanted]
        if not selected:
            return "Which transaction do you mean? Please give its date or line number."
        columns = {
            "reference": "reference", "transaction_time": "transaction_time", "merchant": "merchant",
            "category": "category",
            "payment_method": "payment_method", "account_label": "account_label", "currency": "currency",
            "kind": "transaction_kind", "related_reference": "related_reference",
        }
        details = []
        for row in selected:
            missing = [
                label for field, label in columns.items()
                if not getattr(row, field)
                and not (field == "related_reference" and row.kind not in {"refund", "reversal"})
            ]
            details.append(f"line {row.line}: {', '.join(missing) if missing else 'no optional fields are missing'}")
        return "Missing fields: " + "; ".join(details) + "."

    return None


def _list_answer(label: str, values: list[str], missing_count: int = 0) -> str:
    if not values:
        if missing_count:
            return f"No {label.casefold()} are recorded. {missing_count} transaction(s) have no value for this field."
        return f"No {label.casefold()} are recorded in this statement."
    answer = f"{label}: {', '.join(values)}."
    if missing_count:
        answer += f" {missing_count} transaction(s) have no value for this field."
    return answer


def _unique_labels(values) -> list[str]:
    labels = {}
    for value in values:
        label = value.strip()
        if label:
            labels.setdefault(label.casefold(), label)
    return sorted(labels.values(), key=str.casefold)


def _category_comparison_answer(question: str, transactions: list[Transaction]) -> str | None:
    if not re.search(r"\b(spend|spending|spent|expense|expenses)\b", question):
        return None
    if re.search(
        r"\b(?:transaction kind|transaction type|marked as|classified as|payment method|"
        r"account|merchant|reference)\b",
        question,
    ):
        return None
    match = re.search(
        r"\b(?:on|for)\s+(.+?)\s+(?:or|versus|vs\.?|compared with|compared to|against)\s+(.+?)(?:[?.!]|$)",
        question,
    )
    if not match:
        return None

    categories = {**{name.casefold(): name for name in CATEGORY_RULES}, "fees": "Fees", "uncategorized": "Uncategorized"}
    categories.update({
        spending_category(row).casefold(): spending_category(row)
        for row in transactions if row.direction == "debit" and row.kind != "internal_transfer"
    })
    observed_categories = {
        spending_category(row)
        for row in transactions if row.direction == "debit" and row.kind != "internal_transfer"
    }
    clarification = ambiguous_food_category(question, observed_categories)
    if clarification:
        return clarification
    for key, aliases in FILTER_ALIASES["category"].items():
        label = categories.get(key, key.title())
        categories[key] = label
        categories.update({alias.casefold(): label for alias in aliases})

    requested = []
    for phrase in match.groups():
        value = re.sub(r"\b(?:my|the|category|expenses?|spending)\b", " ", phrase).strip()
        value = " ".join(value.split())
        requested.append(categories.get(value, value.title()))
    first, second = requested

    available_months = sorted({row.date.strftime("%Y-%m") for row in transactions})
    months = explicit_months(question)
    if not months:
        month_number = next(
            (index for index, name in enumerate(MONTHS, 1) if re.search(rf"\b{name}\b", question)),
            None,
        )
        if month_number:
            matches = [month for month in available_months if month.endswith(f"-{month_number:02d}")]
            if len(matches) > 1:
                return f"Which year did you mean for {MONTHS[month_number - 1].title()}?"
            if not matches:
                return f"No {MONTHS[month_number - 1].title()} transactions are recorded in this statement."
            months = matches
    elif not any(month in available_months for month in months):
        return f"No transactions are recorded for {', '.join(months)}."
    selected = [row for row in transactions if not months or row.date.strftime("%Y-%m") in months]

    totals = Counter()
    uncategorized = []
    untyped = []
    for row in selected:
        if row.direction == "debit" and row.kind != "internal_transfer":
            category = spending_category(row)
            totals[category] += row.amount_paise
            if category.casefold() == "uncategorized":
                uncategorized.append(row)
            if not row.kind:
                untyped.append(row)

    notes = []
    if uncategorized:
        amount = sum(row.amount_paise for row in uncategorized)
        debit_label = "debit" if len(uncategorized) == 1 else "debits"
        notes.append(
            f"The comparison has {len(uncategorized)} uncategorized {debit_label} totaling "
            f"₹{Decimal(amount) / 100:,.2f}; they could belong to either category, so the final "
            "comparison is uncertain."
        )
    if untyped:
        amount = sum(row.amount_paise for row in untyped)
        notes.append(
            f"It includes {len(untyped)} debit(s) totaling ₹{Decimal(amount) / 100:,.2f} "
            "with no transaction_kind; unmarked transfers may be included."
        )
    category_note = inferred_category_note(selected)
    if category_note:
        notes.append(category_note)

    known = set(categories.values())
    period = f" in {months[0]}" if len(months) == 1 else ""
    if first not in known or second not in known:
        known_values = sorted((category for category in totals if totals[category]), key=str.casefold)
        summary = ", ".join(
            f"{category}: ₹{Decimal(totals.get(category, 0)) / 100:,.2f}"
            for category in (first, second) if category in known
        )
        missing = second if first in known else first
        if summary:
            summary += ". "
        answer = (
            f"{summary}{missing} is not a defined category in this statement. "
            f"Recorded categories{period}: {', '.join(known_values) or 'none'}. "
            "Should I compare it with one of these categories instead?"
        )
        return " ".join([answer, *notes])

    first_total, second_total = totals.get(first, 0), totals.get(second, 0)
    first_amount = f"₹{Decimal(first_total) / 100:,.2f}"
    second_amount = f"₹{Decimal(second_total) / 100:,.2f}"
    qualifier = "Among categorized transactions, " if uncategorized else ""
    if first_total == second_total:
        start = "spending" if qualifier else "Spending"
        result = f"{qualifier}{start} was equal: {first} {first_amount} and {second} {second_amount}."
    else:
        higher, lower = (first, second) if first_total > second_total else (second, first)
        difference = abs(first_total - second_total)
        start = "you" if qualifier else "You"
        result = (
            f"{qualifier}{start} spent more on {higher} ({first_amount if higher == first else second_amount}) "
            f"than {lower} ({second_amount if lower == second else first_amount}) by "
            f"₹{Decimal(difference) / 100:,.2f}."
        )
    if period:
        result = result[:-1] + period + "."
    return " ".join([result, *notes])
