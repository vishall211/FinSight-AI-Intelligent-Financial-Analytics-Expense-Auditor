import re
from datetime import date
from decimal import Decimal
from difflib import get_close_matches


MONTHS = (
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)
METRICS = {
    "gross_spending": r"spend|spent|spending|expenses?|gross spending",
    "income": r"earn|earned|income|salary|wages|payroll",
    "raw_credits": r"receive|received|credits?|money in",
    "raw_debits": r"debits?|money out",
}
TOTAL_PREFIX = r"(?:how much (?:money )?(?:(?:did i|have i|i|was|were) )?|what (?:(?:was|is|were|are) )?(?:(?:my|the) )?)?"
ISO_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
MONTH_WORD = "|".join(f"{month}|{month[:3]}" for month in MONTHS)
EXPLICIT_MONTH = re.compile(
    rf"\b(?:({MONTH_WORD}|sept)\.?\s+([0-9]{{4}})|([0-9]{{4}}-(?:0[1-9]|1[0-2]))(?!-[0-9]))\b"
)
FOLLOW_UP = re.compile(r"^(?:and\b|what about\b|how about\b|same\b)|\b(?:those|these|them)\b", re.I)
FILTER_ALIASES = {
    "category": {
        "groceries": ("grocery", "supermarket"),
        "dining": ("food", "restaurants", "restaurant", "cafés", "coffee"),
        "transport": ("travel", "commute", "metro", "fuel"),
        "subscriptions": ("subscription",),
    },
    "payment_method": {"bank_transfer": ("bank transfer",), "autopay": ("auto pay",), "card": ("credit card", "debit card")},
    "transaction_kind": {
        "internal_transfer": ("transfer", "transfers", "own accounts"),
        "income": ("salary", "earnings", "earned", "payroll"),
        "purchase": ("purchases",),
        "refund": ("refunds", "refunded"),
        "reversal": ("reversals", "reversed"),
        "fee": ("fees", "charges"),
    },
}
AMOUNT_BOUND = re.compile(
    r"\b(at least|at most|more than|less than|above|below|over|under)\s*"
    r"(?:₹\s*|inr\s+|rs\.?\s+)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.I,
)


class PeriodError(ValueError):
    """The question needs a more specific or valid period."""


def explicit_months(question: str) -> list[str]:
    months = []
    for match in EXPLICIT_MONTH.finditer(question.casefold()):
        if match[3]:
            month = match[3]
        else:
            number = next(index for index, name in enumerate(MONTHS, 1) if name.startswith(match[1]))
            month = f"{match[2]}-{number:02d}"
        if month not in months:
            months.append(month)
    return months


def searchable_text(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def ground_query(arguments: dict, question: str, context: str) -> dict:
    """Keep filters tied to words from the question or a real follow-up."""
    named_months = explicit_months(question)
    if arguments["operation"] == "compare" and len(named_months) == 2:
        for name, month in zip(("scope", "comparison"), named_months):
            period = arguments.setdefault(name, {})
            period.pop("start_date", None)
            period.pop("end_date", None)
            period["month"] = month
    elif len(named_months) == 1 and not (arguments["scope"].get("start_date") or arguments["scope"].get("end_date")):
        arguments["scope"]["month"] = named_months[0]

    names = {match.rstrip("s") for match in re.findall(r"\b(credits?|debits?)\b", question)}
    if len(names) == 1:
        arguments["metric"] = names.pop() + "s"
    if arguments["operation"] == "list" and re.search(r"\b(?:largest|biggest|highest|most expensive|top)\b", question):
        arguments["operation"] = "largest"

    words = f" {searchable_text(context)} "
    for name in ("scope", "comparison"):
        scope = arguments.get(name)
        if scope is None:
            continue
        for field in ("category", "merchant", "payment_method", "account", "transaction_kind", "description", "reference"):
            value = scope.get(field)
            if not value:
                continue
            aliases = FILTER_ALIASES.get(field, {}).get(value.casefold(), ())
            phrases = [value, *aliases]
            if not any(f" {searchable_text(phrase)} " in words for phrase in phrases):
                scope.pop(field)
        if scope.get("amount"):
            amount = Decimal(str(scope["amount"]["rupees"]))
            amounts = [Decimal(match[2].replace(",", "")) for match in AMOUNT_BOUND.finditer(context)]
            if amount not in amounts:
                scope.pop("amount")

    bounds = list(AMOUNT_BOUND.finditer(question))
    if len(bounds) == 1 and arguments["operation"] != "compare":
        bound = bounds[0]
        operators = {
            "at least": "gte", "at most": "lte", "more than": "gt", "less than": "lt",
            "above": "gt", "below": "lt", "over": "gt", "under": "lt",
        }
        arguments["scope"]["amount"] = {"operator": operators[bound[1].casefold()], "rupees": bound[2].replace(",", "")}
    return arguments


def total_arguments(question: str, available_months: list[str]) -> dict[str, str] | None:
    for metric, terms in METRICS.items():
        match = re.fullmatch(rf"{TOTAL_PREFIX}(?:total )?(?:{terms})(?: (.+))?", question)
        if match:
            period = period_arguments(match[1] or "", available_months)
            if period is not None:
                return {"metric": metric, **period}
    return None


def period_arguments(phrase: str, available_months: list[str]) -> dict[str, str] | None:
    if phrase in {"", "overall", "in total", "for the whole statement"}:
        return {}
    if phrase.startswith(("from ", "between ")):
        dates = re.fullmatch(rf"(?:from|between) ({ISO_DATE}) (?:to|and|through) ({ISO_DATE})", phrase)
        if not dates:
            raise PeriodError("Use a range like 2026-09-01 to 2026-09-12.")
        try:
            start, end = map(date.fromisoformat, dates.groups())
        except ValueError as error:
            raise PeriodError("Use valid dates in YYYY-MM-DD format.") from error
        if start > end:
            raise PeriodError("The start date must be on or before the end date.")
        return {"start_date": start.isoformat(), "end_date": end.isoformat()}

    period = re.sub(r"^(?:in|for|during) (?:the )?", "", phrase)
    if re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", period):
        return {"month": period}
    named = re.fullmatch(r"([a-z]+)\.? ?([0-9]{4})?", period)
    if not named:
        return None
    name, year = named.groups()
    if name in {"sep", "sept"}:
        name = "september"
    exact = [month for month in MONTHS if name in {month, month[:3]}]
    matches = exact or get_close_matches(name, MONTHS, n=2, cutoff=0.83)
    if len(matches) != 1:
        return None
    month_number = f"{MONTHS.index(matches[0]) + 1:02d}"
    if year:
        return {"month": f"{year}-{month_number}"}
    matching = [month for month in available_months if month.endswith(f"-{month_number}")]
    if len(matching) == 1:
        return {"month": matching[0]}
    years = {month[:4] for month in available_months}
    if not matching and len(years) == 1:
        return {"month": f"{years.pop()}-{month_number}"}
    raise PeriodError(f"Which year did you mean for {matches[0].title()}?")


def format_total(result: dict) -> str:
    if result["month"]:
        year, month = result["month"].split("-")
        period = f"in {MONTHS[int(month) - 1].title()} {year}"
    elif result["start_date"]:
        period = f"from {result['start_date']} to {result['end_date']} (inclusive)"
    else:
        period = "across the selected statement"

    amounts = result["period"]
    if amounts is None:
        return f"There are no transactions {period}."
    labels = {
        "gross_spending": "Gross spending",
        "income": "Recorded income",
        "raw_credits": "Total credits",
        "raw_debits": "Total debits",
    }
    parts = [
        f"{labels[key]} {period}: ₹{Decimal(amount):,.2f}."
        for key, amount in amounts.items() if key in labels
    ]
    unclassified = Decimal(amounts.get("unclassified_credits", "0"))
    if unclassified:
        parts.append(f"₹{unclassified:,.2f} in credits was not classified as income.")
    return " ".join(parts)
