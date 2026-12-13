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
DATE_CUE = re.compile(
    rf"\b(?:{ISO_DATE}|[0-9]{{4}}-[0-9]{{2}}|{MONTH_WORD}|sept|[0-9]{{4}}|"
    r"(?:last|this|past|previous) (?:day|week|month|year)|today|yesterday)\b"
)
FOLLOW_UP = re.compile(r"^(?:and\b|what about\b|how about\b|same\b)|\b(?:those|these|them)\b", re.I)
RANKING_WORD = re.compile(r"\b(?:highest|most|more|biggest|largest|peak|top)\b")
SPENDING_WORD = re.compile(r"\b(?:spend|spending|spent|expens(?:e|es)|expenc(?:e|es)|expenditure|costs?)\b")
RANKING_WORDS = set(
    "in on at which what i my me do did does is am was were are the a per by for of and or "
    "over across during all whole entire statement csv historically typically usually have had "
    "single one day days date dates daily weekday weekdays week month months monthly hour hours "
    "hourly time times daypart highest most more biggest largest peak top spend spending spent "
    "expense expenses expence expences expenditure cost costs total totals please tell show when".split()
) | set(MONTHS) | {month[:3] for month in MONTHS} | {"sept", "september"}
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


def spending_rank(question: str) -> str | None:
    if not (RANKING_WORD.search(question) and SPENDING_WORD.search(question)):
        return None
    if re.search(r"\b(?:largest|biggest|highest|top) (?:individual )?(?:payments?|transactions?|charges?|debits?)\b", question):
        return None
    if re.search(r"\b(?:weekday|day of (?:the )?week)\b", question):
        return "weekday"
    named = re.search(r"\b(?:which|what|by|per|single) (day|date|month|hour|time)\b", question)
    if named:
        group = {"day": "date", "date": "date", "month": "month", "hour": "hour", "time": "hour"}[named[1]]
    elif re.search(r"\b(?:daily|day)\b", question):
        group = "date"
    elif re.search(r"\b(?:monthly|month)\b", question):
        group = "month"
    elif re.search(r"\b(?:hourly|hour|times?)\b", question):
        group = "hour"
    else:
        return None
    if group == "date" and re.search(r"\band (?:the )?(?:time|hour)\b", question):
        return "date_hour"
    return group


def whole_statement_rank(question: str) -> dict | None:
    group = spending_rank(question)
    words = set(searchable_text(question).split())
    words = {word for word in words if not re.fullmatch(r"[0-9]{4}", word)}
    has_specific_period = bool(
        explicit_months(question)
        or re.search(ISO_DATE, question)
        or re.search(r"\b(?:last|this|past|previous) (?:day|week|month|year)|today|yesterday\b", question)
    )
    if group and words <= RANKING_WORDS:
        arguments = {
            "operation": "breakdown",
            "metric": "spending",
            "group_by": group,
            "limit": 1,
        }
        months = explicit_months(question)
        if has_specific_period and len(months) == 1 and group != "month":
            arguments["scope"] = {"month": months[0]}
        elif has_specific_period:
            return None
        return arguments
    return None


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
    rank = spending_rank(question)
    if rank and arguments["operation"] in {"list", "largest", "total", "breakdown"}:
        arguments.update(operation="breakdown", group_by=rank)
        if not re.search(r"\btop (?:[0-9]+|two|three|four|five|ten)\b", question):
            arguments["limit"] = 1

    words = f" {searchable_text(context)} "
    for name in ("scope", "comparison"):
        scope = arguments.get(name)
        if scope is None:
            continue
        if not DATE_CUE.search(context):
            for field in ("month", "start_date", "end_date"):
                scope.pop(field, None)
        if not re.search(r"\b(?:description|narration|memo|contains|containing)\b|[\"“]", context):
            scope.pop("description", None)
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
