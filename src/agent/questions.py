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


class PeriodError(ValueError):
    """The question needs a more specific or valid period."""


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
