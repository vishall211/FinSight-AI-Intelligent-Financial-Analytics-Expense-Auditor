import csv
import re
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation
from pathlib import Path


REQUIRED_COLUMNS = {"date", "description", "amount", "type"}
AMOUNT_ALIASES = {
    "amount", "transaction_amount", "txn_amount", "value",
    "signed_amount", "signed_transaction_amount", "signed_value",
}
DEBIT_ALIASES = {"debit", "debit_amount", "withdrawal", "withdrawals", "money_out"}
CREDIT_ALIASES = {"credit", "credit_amount", "deposit", "deposits", "money_in"}
DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y",
    "%Y/%m/%d", "%d %b %Y", "%d %B %Y",
)
HEADER_ALIASES = {
    "transaction_date": "date", "posting_date": "date", "value_date": "date",
    "narration": "description", "details": "description", "particulars": "description", "description": "description",
    "merchant_name": "merchant", "category_name": "category", "currency_code": "currency",
    "reference_number": "reference", "transaction_reference": "reference", "txn_id": "reference",
    "time": "transaction_time", "payment_type": "payment_method", "method": "payment_method",
    "account": "account_label", "account_name": "account_label", "transaction_type": "type", "type": "type",
    "debit_credit": "type", "dr_cr": "type",
}
OPTIONAL_COLUMNS = {
    "reference", "transaction_time", "merchant", "category", "payment_method",
    "account_label", "currency", "transaction_kind", "related_reference",
}
class StatementError(ValueError):
    """The CSV cannot be used as a transaction statement."""


@dataclass(frozen=True)
class Transaction:
    line: int
    date: date
    description: str
    amount_paise: int
    direction: str
    reference: str
    transaction_time: str
    merchant: str
    category: str
    payment_method: str
    account_label: str
    currency: str
    kind: str
    related_reference: str


def read_statement(path: Path) -> list[Transaction]:
    with path.open(encoding="utf-8-sig", newline="") as statement:
        reader = csv.reader(statement, strict=True)
        try:
            original_header = [name.strip().lower() for name in next(reader, [])]
            normalized_header = [name.replace(" ", "_").replace("-", "_") for name in original_header]
            signed_amount_present = any(
                name in {"signed_amount", "signed_transaction_amount", "signed_value"}
                for name in normalized_header
            )
            amount_columns = [name for name in normalized_header if name in AMOUNT_ALIASES]
            if len(amount_columns) > 1:
                raise StatementError("The CSV has multiple possible amount columns; keep one or rename the intended column to amount.")
            header = [
                "debit" if name in DEBIT_ALIASES else
                "credit" if name in CREDIT_ALIASES else
                "amount" if name in AMOUNT_ALIASES else HEADER_ALIASES.get(name, name)
                for name in normalized_header
            ]
            if len(header) != len(set(header)):
                raise StatementError("The CSV has duplicate or conflicting columns after mapping common header names.")
            missing = REQUIRED_COLUMNS - set(header)
            if "amount" not in header and {"debit", "credit"}.issubset(header):
                missing.discard("amount")
                missing.discard("type")
            if signed_amount_present:
                # Signed amounts use negative values for debits and positive for credits.
                missing.discard("type")
            if missing:
                raise StatementError(f"Missing required columns: {', '.join(sorted(missing))}.")
            unknown = set(header) - REQUIRED_COLUMNS - OPTIONAL_COLUMNS - {"debit", "credit"}
            if unknown:
                names = ", ".join(repr(name) for name in sorted(unknown))
                raise StatementError(f"Unknown columns: {names}. Use the transaction template.")
            if "amount" not in header and not {"debit", "credit"}.issubset(header):
                raise StatementError("Include an amount column, or both debit and credit columns.")
            if "amount" in header and ("debit" in header or "credit" in header):
                raise StatementError("Use either one amount column or separate debit and credit columns, not both.")

            transactions = []
            while True:
                line = reader.line_num + 1
                values = next(reader, None)
                if values is None:
                    break
                if not values:
                    continue
                if len(values) != len(header):
                    raise StatementError(f"Line {line}: expected {len(header)} columns, got {len(values)}.")
                row = dict(zip(header, (value.strip() for value in values)))
                row = normalize_row(row, line)
                transactions.append(parse_transaction(row, line))
        except csv.Error as error:
            raise StatementError(f"Line {reader.line_num}: invalid CSV ({error}).") from error

    if not transactions:
        raise StatementError("The CSV has no transactions. Add at least one row below the header.")
    return transactions


def normalize_row(row: dict[str, str], line: int) -> dict[str, str]:
    """Normalize common bank exports into FinSight's debit/credit row format."""
    signed_direction = None
    if "amount" not in row:
        debit = row.pop("debit", "").replace(",", "").strip()
        credit = row.pop("credit", "").replace(",", "").strip()
        debit = "" if debit in {"", "0", "0.0", "0.00", "-"} else debit
        credit = "" if credit in {"", "0", "0.0", "0.00", "-"} else credit
        if debit and credit:
            raise StatementError(f"Line {line}: both debit and credit amounts are filled; review this row.")
        amount = debit or credit
        if not amount:
            raise StatementError(f"Line {line}: expected an amount or a filled debit/credit column.")
        row["amount"] = amount
        row["type"] = "debit" if debit else "credit"
    if "amount" in row:
        amount = row["amount"].strip()
        if amount.startswith(("-", "+")) or "type" not in row:
            try:
                numeric = Decimal(amount.replace(",", "").replace("₹", "").replace("INR", "").strip())
            except InvalidOperation as error:
                raise StatementError(f"Line {line}: amount is not a valid number.") from error
            if numeric == 0:
                raise StatementError(f"Line {line}: amount cannot be zero.")
            signed_direction = "debit" if numeric < 0 else "credit"
            if "type" not in row:
                row["type"] = signed_direction
            if amount.startswith(("-", "+")) or "type" not in row:
                amount = format(abs(numeric), "f")
            row["amount"] = amount
    if "type" in row:
        direction = row["type"].strip().casefold()
        if direction in {"dr", "withdrawal", "out", "paid", "payment"}:
            row["type"] = "debit"
        elif direction in {"cr", "deposit", "in", "received", "receipt"}:
            row["type"] = "credit"
        elif direction in {"debit", "credit"}:
            row["type"] = direction
        else:
            raise StatementError(f"Line {line}: transaction type '{row['type']}' is ambiguous; use debit or credit.")
    if "type" not in row:
        raise StatementError(
            f"Line {line}: include a type column or use signed amounts to show debit versus credit."
        )
    if signed_direction and row["type"] != signed_direction:
        raise StatementError(
            f"Line {line}: the signed amount conflicts with the transaction type."
        )
    return row


def parse_transaction(row: dict[str, str], line: int) -> Transaction:
    try:
        transaction_date = parse_date(row["date"])
    except ValueError as error:
        if "ambiguous" in str(error):
            message = "date is ambiguous; use YYYY-MM-DD to avoid choosing the wrong day"
        else:
            message = "date must be valid and use YYYY-MM-DD or an unambiguous common format"
        raise StatementError(f"Line {line}: {message}.") from error

    description = row["description"]
    if not description:
        raise StatementError(f"Line {line}: description cannot be blank.")

    amount = row["amount"]
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", amount):
        raise StatementError(f"Line {line}: amount must be positive with up to two decimal places.")
    rupees, _, paise = amount.partition(".")
    amount_paise = int(rupees) * 100 + int(paise.ljust(2, "0"))
    if amount_paise == 0:
        raise StatementError(f"Line {line}: amount must be greater than zero.")

    direction = row["type"].lower()
    if direction not in {"debit", "credit"}:
        raise StatementError(f"Line {line}: type must be debit or credit.")

    transaction_time = row.get("transaction_time", "")
    if transaction_time:
        try:
            if not re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", transaction_time):
                raise ValueError
            time.fromisoformat(transaction_time)
        except ValueError as error:
            raise StatementError(f"Line {line}: transaction_time must use HH:MM:SS.") from error

    currency = row.get("currency", "").upper()
    if currency and currency != "INR":
        raise StatementError(f"Line {line}: currency must be INR or blank.")

    payment_method = row.get("payment_method", "").strip().casefold()

    kind = row.get("transaction_kind", "").strip().casefold()

    return Transaction(
        line=line,
        date=transaction_date,
        description=description,
        amount_paise=amount_paise,
        direction=direction,
        reference=row.get("reference", ""),
        transaction_time=transaction_time,
        merchant=row.get("merchant", ""),
        category=row.get("category", ""),
        payment_method=payment_method,
        account_label=row.get("account_label", ""),
        currency=currency,
        kind=kind,
        related_reference=row.get("related_reference", ""),
    )


def parse_date(value: str) -> date:
    from datetime import datetime

    matches = set()
    for pattern in DATE_FORMATS:
        try:
            matches.add(datetime.strptime(value, pattern).date())
        except ValueError:
            continue
    if len(matches) > 1:
        raise ValueError("ambiguous date format")
    if matches:
        return matches.pop()
    raise ValueError("unsupported or ambiguous date format")
