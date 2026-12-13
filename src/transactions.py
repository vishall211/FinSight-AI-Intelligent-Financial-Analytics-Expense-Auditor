import csv
import re
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path


REQUIRED_COLUMNS = {"date", "description", "amount", "type"}
OPTIONAL_COLUMNS = {
    "reference", "transaction_time", "merchant", "payment_method",
    "account_label", "currency", "transaction_kind", "related_reference",
}
PAYMENT_METHODS = {"upi", "card", "bank_transfer", "autopay", "cash", "cheque", "other"}
TRANSACTION_KINDS = {"purchase", "income", "refund", "reversal", "internal_transfer", "fee", "other"}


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
    payment_method: str
    account_label: str
    kind: str
    related_reference: str


def read_statement(path: Path) -> list[Transaction]:
    with path.open(encoding="utf-8-sig", newline="") as statement:
        reader = csv.reader(statement, strict=True)
        try:
            header = [name.strip().lower() for name in next(reader, [])]
            if len(header) != len(set(header)):
                raise StatementError("The CSV header contains duplicate column names.")
            missing = REQUIRED_COLUMNS - set(header)
            if missing:
                raise StatementError(f"Missing required columns: {', '.join(sorted(missing))}.")
            unknown = set(header) - REQUIRED_COLUMNS - OPTIONAL_COLUMNS
            if unknown:
                names = ", ".join(repr(name) for name in sorted(unknown))
                raise StatementError(f"Unknown columns: {names}. Use the transaction template.")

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
                transactions.append(parse_transaction(row, line))
        except csv.Error as error:
            raise StatementError(f"Line {reader.line_num}: invalid CSV ({error}).") from error

    if not transactions:
        raise StatementError("The CSV has no transactions. Add at least one row below the header.")
    return transactions


def parse_transaction(row: dict[str, str], line: int) -> Transaction:
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row["date"]):
            raise ValueError
        transaction_date = date.fromisoformat(row["date"])
    except ValueError as error:
        raise StatementError(f"Line {line}: date must be a valid date in YYYY-MM-DD format.") from error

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

    payment_method = row.get("payment_method", "").lower()
    if payment_method and payment_method not in PAYMENT_METHODS:
        raise StatementError(f"Line {line}: invalid payment_method. See the CSV guide for allowed values.")

    kind = row.get("transaction_kind", "").lower()
    if kind and kind not in TRANSACTION_KINDS:
        raise StatementError(f"Line {line}: invalid transaction_kind. See the CSV guide for allowed values.")

    return Transaction(
        line=line,
        date=transaction_date,
        description=description,
        amount_paise=amount_paise,
        direction=direction,
        reference=row.get("reference", ""),
        transaction_time=transaction_time,
        merchant=row.get("merchant", ""),
        payment_method=payment_method,
        account_label=row.get("account_label", ""),
        kind=kind,
        related_reference=row.get("related_reference", ""),
    )
