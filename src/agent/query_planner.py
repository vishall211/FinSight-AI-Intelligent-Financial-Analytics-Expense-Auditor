import re
from functools import lru_cache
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
    r"(?:last|this|past|previous) (?:day|week|month|year)|today|yesterday)\b",
    re.IGNORECASE,
)
FOLLOW_UP = re.compile(
    r"^(?:and\b|what about\b|how about\b|same\b)|\b(?:those|these|them|this|that|it)\b", re.I
)
RANKING_WORD = re.compile(
    r"\b(?:highest|most|more|biggest|largest|peak|top|least|lowest|smallest|minimum|min|priciest|cheapest)\b"
)
SPENDING_WORD = re.compile(
    r"\b(?:spend|spending|spent|expens(?:e|es|ive)|expenc(?:e|es)|expenditure|costs?|"
    r"outgoings?|outflows?|priciest|cheapest)\b"
)
RANKING_WORDS = set(
    "in on at which what where i my me do did does is am was were are the a per by for of and or "
    "over across during all whole entire statement csv historically typically usually have had "
    "single one day days date dates daily weekday weekdays week month months monthly hour hours "
    "hourly time times daypart highest most more biggest largest peak top least lowest smallest minimum min "
    "spend spending spent money wallet go bucket category categories "
    "expense expenses expensive expence expences expenditure cost costs priciest cheapest "
    "outgoing outgoings outflow outflows merchant merchants total totals please tell show when".split()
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
    r"\b(at least|at most|at or above|at or below|no less than|no more than|"
    r"greater than|less than|more than|above|below|over|under)\s*"
    r"(?:₹\s*|inr\s+|rs\.?\s+)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.I,
)
AMOUNT_RANGE = re.compile(
    r"\bbetween\s*(?:₹\s*|inr\s+|rs\.?\s+)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    r"\s+and\s+(?:₹\s*|inr\s+|rs\.?\s+)?([0-9][0-9,]*(?:\.[0-9]{1,2})?)\b",
    re.I,
)


class PeriodError(ValueError):
    """The question needs a more specific or valid period."""


def unsupported_transaction_request(question: str, context: str = "") -> str | None:
    """Identify financial facts that transaction rows cannot establish."""
    text = " ".join((context, question)).casefold()
    if re.search(
        r"\bnet\s*worth\b|\bwealth(?:y)?\b|\brich\b|\bassets?\b.{0,40}\bliabilities\b|"
        r"\bliabilities\b.{0,40}\bassets?\b",
        text,
    ):
        return "This CSV records transactions, not all assets and liabilities, so it cannot determine net worth."

    tax_question = re.search(r"\b(?:tax|taxes|taxation)\b", text)
    tax_transaction = re.search(
        r"\b(?:paid|pay|payment|transaction|charged|spending|expense|purchase)\b", text,
    )
    if tax_question and not tax_transaction:
        return "This CSV can show recorded tax payments, but it cannot calculate tax owed."

    if re.search(r"\bafford(?:able|ability)?\b", text):
        return "This transaction CSV does not show all balances or obligations, so it cannot determine what you can afford."

    investment_question = re.search(
        r"\b(?:investment|investments|portfolio|holding|holdings|stocks?|shares?|mutual funds?)\b",
        text,
    )
    valuation_question = re.search(
        r"\b(?:worth|value|valuation|valued|prices?|returns?|yield|performance)\b", text,
    )
    recorded_investment_activity = re.search(
        r"\b(?:spent|spend|paid|purchase|purchases|transaction|transactions|bought|sold|trade|traded)\b",
        text,
    )
    if investment_question and valuation_question and not recorded_investment_activity:
        return "This CSV records transactions, not current investment prices or holdings, so it cannot value investments."

    future_question = re.search(
        r"\b(?:will|going to|forecast|predict|project(?:ion|ed)?|upcoming|future|next month|next year)\b",
        text,
    )
    money_question = re.search(
        r"\b(?:spend|spending|expenses?|income|earnings?|salary|save|savings|cash flow|refunds?|tax(?:es)?)\b",
        text,
    )
    if future_question and money_question:
        return "This statement contains recorded transactions; it cannot reliably forecast future spending or income."
    return None


def split_compound_question(question: str) -> list[str]:
    """Separate clearly independent questions while keeping comparisons intact."""
    starts_question = (
        r"what|how|which|where|when|who|tell(?: me)?|can(?: you)?|could(?: you)?|"
        r"do(?: you)?|did(?: you)?|is|are|was|were|will|have|has|show|list|compare|"
        r"calculate|find|give|explain|should|why"
    )
    parts = re.split(
        rf"\s*(?:\?+\s*|\.\s+(?=(?:{starts_question})\b)|"
        rf";\s*(?:(?:and|also)\s+)?(?=(?:{starts_question})\b)|"
        rf",\s*(?:and|also)\s+(?=(?:{starts_question})\b)|"
        rf"\s+(?:and|also)\s+(?=(?:{starts_question})\b))",
        question.strip(),
        flags=re.I,
    )
    parts = [re.sub(r"^(?:and|also)\s+", "", part.strip(" \t\r\n,.?!;"), flags=re.I) for part in parts]
    return [part for part in parts if part] if len([part for part in parts if part]) > 1 else [question.strip()]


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


def comparison_arguments(
    question: str,
    available_months: list[str],
    available_values: dict[str, list[str]] | None = None,
) -> dict | None:
    if not re.search(r"\b(compare|difference|change|increase|decrease|higher|lower|between)\b", question, re.I):
        return None
    if AMOUNT_BOUND.search(question) or AMOUNT_RANGE.search(question):
        return None

    # Keep the quick route for plain comparisons. Questions that name a dataset
    # value need the planner so it can preserve that filter.
    for field, labels in (available_values or {}).items():
        candidates = list(labels)
        for label, aliases in FILTER_ALIASES.get(field, {}).items():
            if any(_phrase_in_question(alias, question) for alias in aliases):
                return None
        for label in candidates:
            if _phrase_in_question(label, question):
                return None

    mentions = []
    explicit_spans = []
    for match in EXPLICIT_MONTH.finditer(question):
        if match[3]:
            month = match[3]
        else:
            number = next(index for index, name in enumerate(MONTHS, 1) if name.startswith(match[1]))
            month = f"{match[2]}-{number:02d}"
        mentions.append((match.start(), month))
        explicit_spans.append(match.span())
    month_pattern = re.compile(rf"\b({MONTH_WORD}|sept)\b(?:\.?\s+([0-9]{{4}}))?", re.I)
    for match in month_pattern.finditer(question):
        if any(start <= match.start() < end for start, end in explicit_spans):
            continue
        name = match[1].casefold().rstrip(".")
        if name == "sept":
            name = "september"
        month_number = next(
            index for index, month in enumerate(MONTHS, 1)
            if name in {month, month[:3]}
        )
        if match[2]:
            month = f"{match[2]}-{month_number:02d}"
        else:
            matches = [value for value in available_months if value.endswith(f"-{month_number:02d}")]
            if len(matches) != 1:
                return None
            month = matches[0]
        mentions.append((match.start(), month))
    mentions = [month for _, month in sorted(mentions)]
    if len(mentions) != 2:
        return None

    metric = "spending"
    if re.search(r"\bnet\b", question) and re.search(r"\brefunds?\b", question):
        metric = "net_spending"
    elif re.search(r"\bdebits?\b|\bmoney out\b|\boutgoings?\b|\boutflows?\b", question):
        metric = "debits"
    elif re.search(r"\bcredits?\b|\bmoney in\b|\binflows?\b|\bcash came in\b", question):
        metric = "credits"
    elif re.search(r"\brefunds?\b", question):
        metric = "refunds"
    elif re.search(r"\b(salary|income|earnings?)\b", question):
        metric = "income"
    return {
        "operation": "compare",
        "metric": metric,
        "scope": {"month": mentions[0]},
        "comparison": {"month": mentions[1]},
    }


def searchable_text(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _phrase_in_question(phrase: str, question: str) -> bool:
    words = searchable_text(phrase).split()
    if not words:
        return False
    last = words[-1]
    variants = {last}
    if last.endswith("ies") and len(last) > 3:
        variants.add(last[:-3] + "y")
    elif last.endswith(("ches", "shes", "xes", "zes", "sses")):
        variants.add(last[:-2])
    elif last.endswith("s") and not last.endswith("ss"):
        variants.add(last[:-1])
    if last.endswith("y") and len(last) > 1 and last[-2] not in "aeiou":
        variants.add(last[:-1] + "ies")
    elif last.endswith(("s", "x", "z", "ch", "sh")):
        variants.add(last + "es")
    else:
        variants.add(last + "s")
    normalized_question = f" {searchable_text(question)} "
    prefix = " ".join(words[:-1])
    return any(
        f" {prefix + ' ' if prefix else ''}{variant} " in normalized_question
        for variant in variants
    )


def _explicit_fields_for_value(phrase: str, question: str) -> set[str]:
    value = re.escape(searchable_text(phrase))
    text = searchable_text(question)
    patterns = {
        "category": rf"\b(?:category|categories)\s+(?:is\s+)?{value}\b|\b{value}\s+(?:category|categories)\b",
        "merchant": rf"\b(?:merchant|payee)\s+{value}\b|\b{value}\s+(?:merchant|payee)\b",
        "payment_method": rf"\b(?:payment method|method|channel)\s+{value}\b|\b{value}\s+(?:payment method|method|channel)\b",
        "account": rf"\baccount(?: label)?\s+{value}\b|\b(?:in|from|to|into|of)\s+{value}\s+account(?: label)?\b",
        "transaction_kind": rf"\b(?:transaction kind|kind|type)\s+{value}\b|\b{value}\s+(?:transaction kind|kind|type)\b",
        "reference": rf"\b(?:reference|ref|id)\s+{value}\b|\b{value}\s+(?:reference|ref|id)\b",
    }
    return {field for field, pattern in patterns.items() if re.search(pattern, text)}


def _value_has_field_cue(field: str, phrase: str, question: str) -> bool:
    explicit_fields = _explicit_fields_for_value(phrase, question)
    if explicit_fields:
        return field in explicit_fields
    value = re.escape(searchable_text(phrase))
    text = searchable_text(question)
    after_a_preposition = rf"\b(?:the|my|a|an)?\s*{value}\b"
    cues = {
        "category": (
            re.search(rf"\b(?:on|for)\s+{after_a_preposition}", text)
            or re.search(rf"\b{value}\s+(?:category|spending|expenses?|costs?)\b", text)
        ),
        "merchant": re.search(rf"\b(?:at|from|to|merchant|payee)\s+{after_a_preposition}", text),
        "payment_method": (
            re.search(rf"\b(?:by|via|using|with|through|on|in)\s+{after_a_preposition}", text)
            or re.search(rf"\b{value}\s+(?:spending|expenses?|transactions?|payments?)\b", text)
        ),
        "account": (
            re.search(rf"\baccount\s+{after_a_preposition}", text)
            or re.search(rf"\b(?:in|from|to|into|of)\s+{after_a_preposition}(?:\s+account)?\b", text)
        ),
        "transaction_kind": re.search(
            rf"\b(?:transaction kind|kind|type|classified as|marked as)\s+{after_a_preposition}", text
        ),
        "reference": re.search(rf"\b(?:reference|ref|id|transaction number)\s+{after_a_preposition}", text),
    }
    if cues.get(field):
        return True
    list_item = re.search(
        rf"\b(?:and|or|versus|vs|compared with|compared to)\s+{value}\b", text,
    )
    if not list_item:
        return False
    prefix = text[max(0, list_item.start() - 100):list_item.start()]
    field_markers = {
        "category": r"\b(?:on|for|category|categories)\b",
        "merchant": r"\b(?:at|from|to|merchant|payee)\b",
        "payment_method": r"\b(?:by|via|using|with|through|on|in|payment method|channel)\b",
        "account": r"\b(?:account|in|from|to|into|of)\b",
        "transaction_kind": r"\b(?:transaction kind|kind|type|classified as|marked as)\b",
        "reference": r"\b(?:reference|ref|id|transaction number)\b",
    }
    return bool(re.search(field_markers.get(field, r"(?!)"), prefix))


def ambiguous_observed_filter(question: str, available_values) -> str | None:
    """Ask when one observed value is cued as more than one filter field."""
    matches = {}
    field_names = {
        "category": "a category",
        "merchant": "a merchant",
        "payment_method": "a payment method",
        "account": "an account",
        "transaction_kind": "a transaction kind",
        "reference": "a reference",
    }
    for field, values in available_values.items():
        if field not in field_names:
            continue
        for value in values:
            label = str(value)
            normalized = searchable_text(label)
            if normalized and _phrase_in_question(label, question) and _value_has_field_cue(field, label, question):
                matches.setdefault(normalized, {"label": label, "fields": set()})["fields"].add(field)
    for item in matches.values():
        if len(item["fields"]) > 1:
            fields = sorted(item["fields"], key=lambda field: list(field_names).index(field))
            joined = " and ".join(field_names[field] for field in fields)
            return (
                f"'{item['label']}' appears as both {joined}. "
                f"Which field did you mean?"
            )
    return None


@lru_cache(maxsize=128)
def _observed_value_trie(labels: tuple[str, ...]) -> dict:
    root = {}
    for label in labels:
        words = tuple(re.findall(r"\w+", searchable_text(label)))
        if not words:
            continue
        node = root
        for word in words:
            node = node.setdefault(word, {})
        node.setdefault(None, []).append(label)
    return root


def multiple_observed_filter_values(question: str, available_values, arguments: dict) -> str | None:
    """Ask before silently filtering on only one of several named values."""
    field_names = {
        "category": "category",
        "merchant": "merchant",
        "payment_method": "payment method",
        "account": "account",
        "transaction_kind": "transaction kind",
        "reference": "reference",
    }
    normalized_question = searchable_text(question)
    connectors = {"and", "or", "versus", "vs", "compared with", "compared to"}
    question_words = list(re.finditer(r"\w+", normalized_question))
    words = [match.group() for match in question_words]
    for field, field_name in field_names.items():
        labels = tuple(sorted({str(value) for value in available_values.get(field, ())}))
        trie = _observed_value_trie(labels)
        matches = []
        for start, word in enumerate(words):
            node = trie
            end = start
            while end < len(words) and words[end] in node:
                node = node[words[end]]
                end += 1
                for label in node.get(None, ()):
                    matches.append((
                        question_words[start].start(),
                        question_words[end - 1].end(),
                        label,
                    ))
        matches.sort(key=lambda match: (match[0], -(match[1] - match[0])))
        distinct = []
        for match in matches:
            if any(match[0] < existing[1] and match[1] > existing[0] for existing in distinct):
                continue
            if not any(searchable_text(match[2]) == searchable_text(existing[2]) for existing in distinct):
                distinct.append(match)
        if len(distinct) < 2:
            continue
        linked_values = [distinct[0]]
        for previous, current in zip(distinct, distinct[1:]):
            connector = normalized_question[previous[1]:current[0]].strip()
            if connector in connectors or not connector:
                linked_values.append(current)
            else:
                linked_values = [current]
        if len(linked_values) < 2:
            continue

        # A comparison can represent two values in separate scopes. Keep it only
        # when both named labels are present in the validated plan.
        if arguments.get("operation") == "compare" and len(linked_values) == 2:
            first_scope = arguments.get("scope") or {}
            second_scope = arguments.get("comparison") or {}
            planned = {
                searchable_text(str(first_scope.get(field, ""))),
                searchable_text(str(second_scope.get(field, ""))),
            }
            requested = {searchable_text(linked_values[0][2]), searchable_text(linked_values[1][2])}
            if requested == planned:
                continue

        labels = [match[2] for match in linked_values]
        if len(labels) == 2:
            joined = f"{labels[0]} or {labels[1]}"
        else:
            joined = ", ".join(labels[:-1]) + f", or {labels[-1]}"
        return (
            f"This request names multiple {field_name} values: {joined}. "
            f"I can filter on one at a time. Which one do you mean, or would you like to compare them?"
        )
    return None


def ambiguous_food_category(question: str, available_categories) -> str | None:
    """Ask when food could refer to both grocery and dining categories."""
    labels = {searchable_text(str(value)) for value in available_categories}
    if not {"groceries", "dining"} <= labels:
        return None
    if "food" in labels:
        return None
    if not re.search(r"\bfood\b", question, re.I):
        return None
    is_category_filter = _value_has_field_cue("category", "food", question)
    is_category_comparison = bool(
        re.search(r"\b(?:grocer(?:y|ies)|dining|restaurant|food)\b.{0,40}\b(?:or|versus|vs\.?|compared with|compared to|against)\b|"
                  r"\b(?:or|versus|vs\.?|compared with|compared to|against)\b.{0,40}\bfood\b", question, re.I)
    )
    if is_category_filter or is_category_comparison:
        return (
            "This statement has both Groceries and Dining. “Food” could refer to either. "
            "Which category do you mean?"
        )
    return None


def _requested_group_fields(question: str) -> list[str]:
    match = re.search(
        r"\b(?:group(?:ed|ing)?|breakdown|break(?:\s+|en\s+)down)\b"
        r"(?:(?![?.!]).)*?\bby\s+(?:both\s+)?(.+?)(?:[?.!]|$)",
        question,
    )
    if not match:
        return []
    fields = {
        "category": r"categor(?:y|ies)",
        "merchant": r"merchants?",
        "payment method": r"payment methods?",
        "account": r"accounts?",
        "transaction kind": r"transaction kinds?",
        "month": r"months?",
        "week": r"weeks?",
        "date": r"dates?",
        "weekday": r"weekdays?|days? of (?:the )?week",
        "hour": r"hours?|times?",
    }
    tail = match[1]
    return [label for label, pattern in fields.items() if re.search(rf"\b(?:{pattern})\b", tail)]


def group_clarification(question: str) -> str | None:
    fields = _requested_group_fields(question)
    if len(fields) < 2:
        return None
    return (
        "I can group spending by one field at a time. "
        f"Which should I use: {fields[0]} or {fields[1]}?"
    )


def spending_rank(question: str) -> str | None:
    money_destination_question = re.search(
        r"\bwhere\s+(?:did|does|do)\b.{0,40}\b(?:money|wallet|spending)\b.{0,20}\bgo\b",
        question,
    )
    has_financial_metric = re.search(
        r"\b(?:debits?|credits?|inflows?|outflows?|income|earnings?)\b", question,
    )
    if not (
        (RANKING_WORD.search(question) and (SPENDING_WORD.search(question) or has_financial_metric))
        or money_destination_question
    ):
        return None
    if re.search(
        r"\b(?:largest|biggest|highest|top) (?:individual )?"
        r"(?:payments?|transactions?|charges?|debits?)\b"
        r"(?!\s+(?:total|spending|amount|sum)\b)", question,
    ):
        return None
    if re.search(r"\b(?:weekday|day of (?:the )?week)\b", question):
        return "weekday"
    if re.search(r"\b(?:categories|category|buckets?|areas?)\b", question) or money_destination_question:
        return "category"
    if re.search(r"\bmerchants?\b", question):
        return "merchant"
    named = re.search(r"\b(?:which|what|by|per|single) (day|date|week|month|hour|time)\b", question)
    if named:
        group = {"day": "date", "date": "date", "week": "week", "month": "month", "hour": "hour", "time": "hour"}[named[1]]
    elif re.search(r"\bweekday\b", question):
        group = "weekday"
    elif re.search(r"\b(?:day|date|week|month|hour|time)\b", question):
        name = re.search(r"\b(day|date|week|month|hour|time)\b", question)[1]
        group = {"day": "date", "date": "date", "week": "week", "month": "month", "hour": "hour", "time": "hour"}[name]
    elif re.search(r"\b(?:daily|day)\b", question):
        group = "date"
    elif re.search(r"\b(?:monthly|month)\b", question):
        group = "month"
    elif re.search(r"\b(?:weekly|week)\b", question):
        group = "week"
    elif re.search(r"\b(?:hourly|hour|times?)\b", question):
        group = "hour"
    elif re.search(r"\bwhen\b", question):
        group = "date"
    else:
        return None
    if group == "date" and re.search(r"\band (?:the )?(?:time|hour)\b", question):
        return "date_hour"
    return group


def ranking_direction(question: str) -> str:
    if re.search(r"\b(?:least|lowest|smallest|minimum|min|cheapest)\b", question):
        return "lowest"
    return "highest"


def _requested_limit(question: str, default: int = 5) -> int:
    words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
        "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
        "nineteen": 19, "twenty": 20,
    }
    number_word = "|".join(words)
    number = rf"(?:[0-9]+|{number_word})"
    patterns = (
        rf"\b(?:top|first|last|latest)\s+({number})\b",
        rf"\b({number})\s+(?:largest|biggest|highest|smallest|lowest|recent|latest)\b",
        rf"\b(?:largest|biggest|highest|smallest|lowest)\s+({number})\s+(?:transactions?|payments?|charges?|debits?|credits?|rows?)\b",
        rf"\b(?:show|list|give|display)\s+({number})\s+(?:transactions?|payments?|charges?|debits?|credits?|rows?)\b",
    )
    match = next((match for pattern in patterns if (match := re.search(pattern, question, re.I))), None)
    if not match:
        return default
    selected = match[1].casefold()
    count = int(selected) if selected.isdecimal() else words[selected]
    return min(max(count, 1), 20)


def _ranking_limit(question: str, group: str) -> int:
    plural_group = {
        "category": r"\b(?:categories|buckets|areas)\b",
        "merchant": r"\bmerchants\b",
        "month": r"\bmonths\b",
        "week": r"\bweeks\b",
        "date": r"\b(?:days|dates)\b",
        "weekday": r"\bweekdays\b",
        "hour": r"\b(?:hours|times)\b",
    }
    default = 5 if re.search(plural_group.get(group, r"(?!)"), question) else 1
    return _requested_limit(question, default=default)


def whole_statement_rank(question: str) -> dict | None:
    group = spending_rank(question)
    words = set(searchable_text(question).split())
    words = {word for word in words if not re.fullmatch(r"[0-9]{4}", word)}
    has_specific_period = bool(
        explicit_months(question)
        or re.search(ISO_DATE, question)
        or re.search(r"\b(?:last|this|past|previous) (?:day|week|month|year)|today|yesterday\b", question)
    )
    number_words = {
        "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
        "eighteen", "nineteen", "twenty",
    }
    allowed_words = RANKING_WORDS | number_words
    unknown_words = words - allowed_words
    numeric_limits = {word for word in unknown_words if word.isdecimal() and 1 <= int(word) <= 20}
    if group and not (unknown_words - numeric_limits):
        arguments = {
            "operation": "breakdown",
            "metric": (
                "debits" if re.search(r"\b(?:debits?|outgoings?|outflows?|money out|cash outflow)\b", question)
                else "credits" if re.search(r"\b(?:credits?|inflows?|money in|cash inflow)\b", question)
                else "spending"
            ),
            "group_by": group,
            "rank_direction": ranking_direction(question),
            "limit": _ranking_limit(question, group),
        }
        months = explicit_months(question)
        if group == "week" and not months and not re.search(ISO_DATE, question) and (year_match := re.search(r"\b(20[0-9]{2})\b", question)):
            year = int(year_match[1])
            arguments["scope"] = {"start_date": f"{year}-01-01", "end_date": f"{year}-12-31"}
        elif has_specific_period and len(months) == 1 and group != "month":
            arguments["scope"] = {"month": months[0]}
        elif has_specific_period:
            return None
        return arguments
    return None


def ground_query(
    arguments: dict,
    question: str,
    context: str,
    available_months: list[str] | None = None,
    available_values: dict[str, set[str]] | None = None,
) -> dict:
    """Keep filters tied to words from the question or a real follow-up."""
    relevant_context = context if FOLLOW_UP.search(question) else ""
    unsupported_reason = unsupported_transaction_request(question, relevant_context)
    if unsupported_reason:
        arguments.update(
            operation="unsupported", metric="spending", scope={}, comparison=None,
            clarification="", rank_direction="highest", include_all_groups=False,
        )
        return arguments
    arguments.setdefault("rank_direction", "highest")
    arguments.setdefault("limit", 5)
    arguments.setdefault("include_all_groups", False)
    arguments.setdefault("scope", {})
    if re.search(r"\b(?:each|every|per|weekly|week by week)\s+weeks?\b|\bweekly\b|\bby weeks?\b", question):
        arguments.update(
            operation="breakdown", group_by="week", rank_direction="none",
            include_all_groups=True,
        )
        if SPENDING_WORD.search(question):
            arguments["metric"] = "spending"
        ranking = re.search(r"\b(?:highest|most|least|lowest|smallest|biggest|largest|top)\b", question)
        if ranking:
            arguments["rank_direction"] = ranking_direction(question)
        year_match = re.search(r"\b(20[0-9]{2})\b", question)
        if year_match and not explicit_months(question) and not re.search(ISO_DATE, question):
            year = int(year_match[1])
            arguments["scope"].update(month=None, start_date=f"{year}-01-01", end_date=f"{year}-12-31")
    clarification = group_clarification(question)
    if clarification:
        arguments.update(
            operation="clarify",
            scope={},
            comparison=None,
            rank_direction="highest",
            limit=5,
            include_all_groups=False,
            clarification=clarification,
        )
        return arguments
    if arguments.get("operation") == "duplicates":
        arguments["metric"] = "spending"
    requested_groups = _requested_group_fields(question)
    if len(requested_groups) == 1 and arguments.get("operation") == "breakdown":
        arguments["group_by"] = requested_groups[0].replace(" ", "_")
        if not RANKING_WORD.search(question):
            arguments["rank_direction"] = "none"
            arguments["include_all_groups"] = True
    named_months = explicit_months(question)
    available_months = available_months or []
    available_values = available_values or {}
    filter_clarification = ambiguous_observed_filter(question, available_values)
    if filter_clarification:
        arguments.update(
            operation="clarify", metric="spending", scope={}, comparison=None,
            clarification=filter_clarification, rank_direction="highest", include_all_groups=False,
        )
        return arguments
    multiple_filter_clarification = multiple_observed_filter_values(
        question, available_values, arguments,
    )
    if multiple_filter_clarification:
        arguments.update(
            operation="clarify", metric="spending", scope={}, comparison=None,
            clarification=multiple_filter_clarification, rank_direction="highest",
            include_all_groups=False,
        )
        return arguments
    food_clarification = ambiguous_food_category(
        question, available_values.get("category", ()),
    )
    if food_clarification:
        arguments.update(
            operation="clarify", metric="spending", scope={}, comparison=None,
            clarification=food_clarification, rank_direction="highest", include_all_groups=False,
        )
        return arguments
    grounding_text = " ".join(part for part in (context, question) if part).strip()
    ambiguous_months = []
    unavailable_months = []
    unavailable_values = []
    ambiguous_values = []

    # Small local models sometimes attach a real CSV label to the wrong field.
    # Trust the question's field cue and the exact value inventory over that guess.
    for field, value in list(arguments["scope"].items()):
        if field not in available_values or not isinstance(value, str) or not value:
            continue
        normalized_value = searchable_text(value)
        current_matches = any(
            normalized_value == searchable_text(candidate)
            for candidate in available_values[field]
        )
        current_has_cue = _value_has_field_cue(field, value, question)
        if current_matches and current_has_cue:
            continue
        matching_fields = [
            other_field
            for other_field, candidates in available_values.items()
            if other_field != field
            and not arguments["scope"].get(other_field)
            and any(normalized_value == searchable_text(candidate) for candidate in candidates)
            and _value_has_field_cue(other_field, value, question)
        ]
        if len(matching_fields) == 1 and not current_has_cue:
            arguments["scope"][matching_fields[0]] = value
            arguments["scope"].pop(field)

    # Recover observed filters the planner may omit when their values appear
    # explicitly in the question, such as a custom method like ACH.
    for field in ("category", "merchant", "payment_method", "account", "transaction_kind", "reference"):
        if arguments["scope"].get(field) or field not in available_values:
            continue
        matches = []
        for value in available_values[field]:
            normalized = searchable_text(value)
            aliases = next(
                (aliases for label, aliases in FILTER_ALIASES.get(field, {}).items()
                 if searchable_text(label) == normalized),
                (),
            )
            phrases = (value, *aliases)
            mentioned = any(
                _phrase_in_question(phrase, question)
                and _value_has_field_cue(field, phrase, question)
                for phrase in phrases
            )
            if mentioned:
                matches.append(value)
        matches = list(dict.fromkeys(matches))
        if len(matches) == 1:
            arguments["scope"][field] = matches[0]
    mentioned_month_numbers = [
        index for index, month in enumerate(MONTHS, 1)
        if re.search(rf"\b(?:{month}|{month[:3]})\b", question, re.I)
    ]
    if re.search(r"\bsept\b", question) and 9 not in mentioned_month_numbers:
        mentioned_month_numbers.append(9)
    if mentioned_month_numbers:
        named_month_numbers = {
            int(value[-2:]) for value in named_months if re.fullmatch(r"[0-9]{4}-[0-9]{2}", value)
        }
        for month_number in mentioned_month_numbers:
            if month_number in named_month_numbers:
                continue
            matches = [month for month in available_months if month.endswith(f"-{month_number:02d}")]
            if len(matches) == 1:
                named_months.append(matches[0])
            elif len(matches) > 1:
                ambiguous_months.append(MONTHS[month_number - 1].title())
            else:
                year = min((month[:4] for month in available_months), default="")
                if year:
                    unavailable_months.append(f"{year}-{month_number:02d}")
    if len(named_months) > 1:
        def month_position(value: str) -> int:
            month_number = int(value[-2:])
            name = MONTHS[month_number - 1]
            match = re.search(rf"\b(?:{name}|{name[:3]})\b", question, re.I)
            return match.start() if match else len(question)

        named_months.sort(key=month_position)
    comparison_cue = re.search(r"\b(compare|difference|change|increase|decrease|higher|lower)\b", question)
    if len(named_months) == 2 and comparison_cue and not re.search(ISO_DATE, question):
        arguments.update(
            operation="compare",
            scope={**arguments.get("scope", {}), "month": named_months[0]},
            comparison={"month": named_months[1]},
        )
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
    if re.search(r"\brefunds?\b", question):
        if re.search(r"\bnet\b", question):
            arguments["metric"] = "net_spending"
            if arguments.get("operation") != "compare":
                arguments["operation"] = "total"
            arguments["scope"].pop("transaction_kind", None)
        elif re.search(r"\bpurchase\b", question) and re.search(r"\bspend|spending\b", question):
            arguments["metric"] = "spending"
            arguments["scope"]["transaction_kind"] = "purchase"
        else:
            arguments["metric"] = "refunds"
            arguments["scope"].pop("transaction_kind", None)
    elif re.search(
        r"\bdebits?\b|\bpayments? out\b|\bpaid out\b|\b(?:money|cash) out(?:flow)?\b|"
        r"\boutgoings?\b|\boutflows?\b|"
        r"\bwent out\b|\bwithdrawals?\b|\boutgoing (?:transactions?|payments?)\b|"
        r"\bamount paid out\b|\b(?:money|funds) (?:left|deducted from) (?:my )?account\b",
        question,
    ):
        arguments["metric"] = "debits"
        arguments["scope"].pop("transaction_kind", None)
    elif re.search(
        r"\bcredits?\b|\b(?:money|cash|funds?) (?:in|received|came in|comes in|coming in)\b|"
        r"\b(?:cash|money|funds?) inflows?\b|"
        r"\b(?:incoming|received) (?:money|transactions?)\b|\bdeposits?\b|"
        r"\b(?:total )?amount (?:was )?(?:received|credited)\b|"
        r"\b(?:total|sum) (?:money )?(?:received|credited)\b",
        question,
    ):
        arguments["metric"] = "credits"
        arguments["scope"].pop("transaction_kind", None)
        if re.search(r"\b(?:cash|money|funds?) (?:came|comes|coming) in\b|\binflows?\b", question):
            if searchable_text(str(arguments["scope"].get("payment_method", ""))) == "cash":
                arguments["scope"].pop("payment_method", None)
    elif re.search(r"\brefunds?\b|\brefunded\b|\bmoney refunded\b", question):
        arguments["metric"] = "refunds"
        arguments["scope"]["transaction_kind"] = "refund"
    elif re.search(r"\b(?:salary|income|earnings?)\b", question):
        arguments["metric"] = "income"
        if arguments["scope"].get("transaction_kind") == "income":
            arguments["scope"].pop("transaction_kind", None)
        if arguments["scope"].get("account", "").casefold() in {"salary", "income", "earnings"}:
            arguments["scope"].pop("account", None)
    if arguments["metric"] == "refunds" and arguments["scope"].get("transaction_kind", "").casefold() == "refund":
        arguments["scope"].pop("transaction_kind", None)
    if arguments["metric"] != "net_spending" and re.search(r"\bpurchase\b", question) and re.search(
        r"\bspend|spending\b", question
    ):
        arguments["scope"]["transaction_kind"] = "purchase"
    if re.search(r"\b(?:highest|largest|biggest|top)\b", question) and re.search(
        r"\b(?:individual )?(?:debit )?(?:transaction|payment|charge)\b", question
    ):
        arguments["operation"] = "largest"
        if re.search(r"\bdebits?\b", question):
            arguments["metric"] = "debits"
        if not re.search(r"\btop (?:[0-9]+|two|three|four|five|ten)\b", question):
            arguments["limit"] = 1
    if arguments["operation"] == "largest":
        arguments["limit"] = _requested_limit(question, default=1)
    if arguments["operation"] == "list":
        arguments["limit"] = _requested_limit(question, default=5)
    if re.search(r"\b(?:count|how many|number of)\b", question) and re.search(
        r"\b(?:debits?|credits?|transactions?|payments?|rows?|outgoing|refunds?|earnings?|salary|payroll|income)\b",
        question,
    ):
        arguments["operation"] = "count"
        if re.search(r"\brefunds?\b|\brefunded\b", question):
            arguments["metric"] = "refunds"
        elif re.search(r"\b(?:income|salary|earnings?|payroll|wages?)\b", question):
            arguments["metric"] = "income"
        elif re.search(
            r"\bdebits?\b|\bpayments? out\b|\bpaid out\b|\bwent out\b|"
            r"\boutgoing (?:transactions?|payments?)\b|\bwithdrawals?\b|\bmoney out\b",
            question,
        ):
            arguments["metric"] = "debits"
        elif re.search(r"\bcredits?\b|\bcredited\b|\bincoming\b|\bdeposits?\b", question):
            arguments["metric"] = "credits"
        else:
            arguments["metric"] = "transactions"
    if re.search(r"\b(?:biggest|largest|highest|top)\b", question) and re.search(r"\bdebits?\b", question):
        arguments["operation"] = "largest"
        arguments["metric"] = "debits"
        arguments["limit"] = _requested_limit(question, default=1)
        arguments["scope"].pop("transaction_kind", None)
    if re.search(r"\b(?:least|lowest|smallest|minimum|min|cheapest)\b", question) and SPENDING_WORD.search(question):
        group = spending_rank(question)
        if group is None:
            group = "date" if re.search(r"\b(?:day|date|when)\b", question) else None
        if group is not None:
            metric = arguments["metric"] if arguments["metric"] in {"debits", "credits"} else "spending"
            arguments.update(
                operation="breakdown", metric=metric, group_by=group,
                rank_direction="lowest", limit=1,
            )
    if re.search(r"\bmerchant\b", question) and re.search(r"\b(?:highest|largest|most)\b", question):
        if re.search(r"\b(?:total )?spending\b", question):
            arguments.update(
                operation="breakdown", metric="spending", group_by="merchant",
                limit=_requested_limit(question, default=1),
            )
    if arguments["operation"] == "list" and re.search(r"\b(?:largest|biggest|highest|most expensive|top)\b", question):
        arguments["operation"] = "largest"
    rank = spending_rank(question)
    if rank and arguments["operation"] in {"list", "largest", "total", "breakdown"}:
        metric = arguments["metric"] if arguments["metric"] in {"debits", "credits"} else "spending"
        arguments.update(operation="breakdown", metric=metric, group_by=rank)
        arguments["rank_direction"] = ranking_direction(question)
        arguments["limit"] = _ranking_limit(question, rank)
        arguments["include_all_groups"] = False
    if arguments["rank_direction"] == "lowest" and arguments["operation"] == "largest":
        arguments.update(operation="breakdown", metric="spending", group_by="date", limit=1)
        arguments["rank_direction"] = "lowest"
        arguments["include_all_groups"] = False

    date_range = re.search(
        rf"\b(?:from|between)\s+({ISO_DATE})\s+(?:to|through|and)\s+({ISO_DATE})\b",
        question,
    )
    if date_range:
        try:
            period = period_arguments(
                f"from {date_range[1]} to {date_range[2]}", available_months,
            )
        except PeriodError as error:
            arguments.update(
                operation="clarify", scope={}, comparison=None,
                clarification=str(error), rank_direction="highest",
                include_all_groups=False,
            )
            return arguments
        arguments["scope"].pop("month", None)
        arguments["scope"].update(period)

    for name in ("scope", "comparison"):
        scope = arguments.get(name)
        if scope is None:
            continue
        if not DATE_CUE.search(grounding_text):
            for field in ("month", "start_date", "end_date"):
                scope.pop(field, None)
        if not re.search(r"\b(?:description|narration|memo|contains|containing)\b|[\"“]", grounding_text):
            scope.pop("description", None)
        for field in ("category", "merchant", "payment_method", "account", "transaction_kind", "description", "reference"):
            value = scope.get(field)
            if not value:
                continue
            aliases = FILTER_ALIASES.get(field, {}).get(value.casefold(), ())
            if field == "transaction_kind" and not _value_has_field_cue(field, value, question):
                merchant = scope.get("merchant", "")
                merchant_aliases = FILTER_ALIASES.get("transaction_kind", {}).get(value.casefold(), ())
                if merchant and _value_has_field_cue("merchant", merchant, question) and any(
                    _phrase_in_question(alias, merchant) for alias in merchant_aliases
                ):
                    scope.pop(field)
                    continue
            if not _value_has_field_cue(field, value, question):
                overlaps_grounded_field = any(
                    other_field != field
                    and _value_has_field_cue(other_field, other_value, question)
                    and _phrase_in_question(value, other_value)
                    for other_field, other_value in scope.items()
                    if isinstance(other_value, str) and other_value
                )
                if overlaps_grounded_field:
                    scope.pop(field)
                    continue
            phrases = [value, *aliases]
            if not any(_phrase_in_question(phrase, grounding_text) for phrase in phrases):
                scope.pop(field)
                continue
            known_values = available_values.get(field)
            if field in available_values and field != "description":
                normalized_value = searchable_text(value)
                if field == "merchant":
                    exact = [
                        candidate for candidate in known_values
                        if normalized_value == searchable_text(candidate)
                    ]
                    matches = exact or [
                        candidate for candidate in known_values
                        if normalized_value in searchable_text(candidate)
                    ]
                else:
                    matches = [
                        candidate for candidate in known_values
                        if normalized_value == searchable_text(candidate)
                    ]
                matches = list(dict.fromkeys(matches))
                if not matches:
                    unavailable_values.append(f"{field.replace('_', ' ')} '{value}'")
                    scope.pop(field)
                elif field == "merchant" and len(matches) > 1:
                    choices = ", ".join(matches[:5])
                    ambiguous_values.append(f"merchant '{value}' matches multiple values: {choices}")
                    scope.pop(field)
                else:
                    scope[field] = matches[0]
        if scope.get("amount"):
            amount = Decimal(str(scope["amount"]["rupees"]))
            amounts = [Decimal(match[2].replace(",", "")) for match in AMOUNT_BOUND.finditer(grounding_text)]
            if amount not in amounts:
                scope.pop("amount")
        if scope.get("amount_range") and not AMOUNT_RANGE.search(grounding_text):
            scope.pop("amount_range")

    amount_range = AMOUNT_RANGE.search(question)
    if amount_range:
        minimum, maximum = (
            Decimal(value.replace(",", "")) for value in amount_range.groups()
        )
        if minimum > maximum:
            arguments.update(
                operation="clarify",
                metric="spending",
                scope={},
                clarification="The lower amount is greater than the upper amount. Which range did you mean?",
            )
        else:
            arguments["scope"].pop("amount", None)
            arguments["scope"]["amount_range"] = {
                "minimum_rupees": str(minimum),
                "maximum_rupees": str(maximum),
            }
    bounds = list(AMOUNT_BOUND.finditer(question))
    if len(bounds) == 1:
        bound = bounds[0]
        operators = {
            "at least": "gte", "no less than": "gte", "at or above": "gte",
            "at most": "lte", "no more than": "lte", "at or below": "lte",
            "more than": "gt", "greater than": "gt", "less than": "lt",
            "above": "gt", "below": "lt", "over": "gt", "under": "lt",
        }
        arguments["scope"]["amount"] = {"operator": operators[bound[1].casefold()], "rupees": bound[2].replace(",", "")}
    if ambiguous_months:
        names = ", ".join(dict.fromkeys(ambiguous_months))
        arguments.update(
            operation="clarify",
            metric="spending",
            clarification=f"Which year did you mean for {names}?",
        )
    if unavailable_months:
        periods = ", ".join(dict.fromkeys(unavailable_months))
        arguments.update(
            operation="clarify",
            metric="spending",
            scope={},
            clarification=f"No transactions are recorded for {periods}.",
        )
    if unavailable_values:
        missing = ", ".join(dict.fromkeys(unavailable_values))
        arguments.update(
            operation="clarify",
            metric="spending",
            scope={},
            clarification=f"The selected statement has no matching {missing}. Please check the CSV or choose a value that appears in it.",
        )
    if ambiguous_values:
        details = "; ".join(dict.fromkeys(ambiguous_values))
        arguments.update(
            operation="clarify",
            metric="spending",
            scope={},
            clarification=f"That filter is ambiguous: {details}. Which one did you mean?",
        )
    if arguments.get("operation") != "clarify":
        arguments["clarification"] = ""
        if arguments.get("operation") != "breakdown":
            arguments["rank_direction"] = "highest"
            arguments["include_all_groups"] = False
    else:
        arguments["rank_direction"] = "highest"
        arguments["include_all_groups"] = False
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
        if not re.match(rf"^(?:from|between)\s+{ISO_DATE}\b", phrase):
            return None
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
