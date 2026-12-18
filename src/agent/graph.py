import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager, redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4

from httpx import RequestError
from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_ollama import ChatOllama
from langgraph.errors import GraphRecursionError
from langsmith import tracing_context
from ollama import AsyncClient, ResponseError

from ..config import PROJECT_DIR, ollama_settings, run_with_trace
from ..prompts import AUDIT_PROMPT, QUERY_PROMPT
from ..audit import inferred_category_note, spending_category, uncategorized_spending_note
from ..transactions import read_statement
from .query_planner import (
    AMOUNT_BOUND,
    AMOUNT_RANGE,
    FOLLOW_UP,
    PeriodError,
    comparison_arguments,
    explicit_months,
    format_total,
    ground_query,
    group_clarification,
    split_compound_question,
    total_arguments,
    unsupported_transaction_request,
    whole_statement_rank,
)
from .statement_profile import statement_profile_answer
from .query_engine import StatementQuery, StatementScope


TOP_CATEGORY_QUESTION = re.compile(
    r"(?:where (?:did |do )?i (?:spend|spent|expend|ecpend) (?:the )?(?:most|more)"
    r"|(?:what|which) (?:is |was )?(?:my )?(?:top|highest) spending category"
    r"|which category (?:did |do )?i (?:spend|spent) (?:the )?most(?: (?:in|on))?)"
)
GREETING = re.compile(
    r"^(?:hi+|hello+|hey+|good morning|good afternoon|good evening|how are you|thanks|thank you)[!.?, ]*$",
    re.IGNORECASE,
)
STATEMENT_CONTEXT = re.compile(
    r"\b(?:statement|transaction|csv|spend|spent|spending|expense|expenses|income|earn|salary|"
    r"credit|debit|merchant|category|categories|refund|duplicate|payment|account|balance|"
    r"financial|money|rupees?|inr|₹|saving|savings|cash flow)\b",
    re.IGNORECASE,
)


class AgentError(RuntimeError):
    """The agent cannot answer with the current setup."""


async def connect_ollama() -> ChatOllama:
    model, base_url = ollama_settings()
    client = AsyncClient(host=base_url, timeout=5)
    try:
        await client.show(model)
    except (ConnectionError, RequestError, TimeoutError):
        start_local_ollama(base_url)
        for _ in range(20):
            await asyncio.sleep(0.5)
            try:
                await client.show(model)
                break
            except (ConnectionError, RequestError, TimeoutError):
                continue
            except ResponseError as error:
                if error.status_code == 404:
                    raise AgentError(f"The model is missing. Run: ollama pull {model}") from error
                raise AgentError(f"Ollama could not load {model}: {error}") from error
        else:
            raise AgentError(
                "Could not start Ollama. Check that port 11434 is available and try again."
            )
    except ResponseError as error:
        if error.status_code == 404:
            raise AgentError(f"The model is missing. Run: ollama pull {model}") from error
        raise AgentError(f"Ollama could not load {model}: {error}") from error
    return ChatOllama(
        model=model,
        base_url=base_url,
        temperature=0,
        reasoning=False,
        num_ctx=8192,
        num_predict=512,
        client_kwargs={"timeout": 120},
    )


def recover_query_plan(planned, question, context, months, available_values):
    """Recover a structured query only when grounding can validate it safely."""
    parsed = planned.get("parsed")
    if parsed is not None:
        return parsed

    raw_message = planned.get("raw")
    content = getattr(raw_message, "content", "")
    if not isinstance(content, str):
        return None
    try:
        raw = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None

    arguments = {
        key: value for key, value in raw.items()
        if key in StatementQuery.model_fields
    }
    scope_fields = set(StatementScope.model_fields)
    for field in ("scope", "comparison"):
        scope = arguments.get(field)
        if not isinstance(scope, dict):
            if field == "scope":
                arguments[field] = {}
            else:
                arguments[field] = None
            continue
        arguments[field] = {key: value for key, value in scope.items() if key in scope_fields}

    grounding_text = " ".join(part for part in (context, question) if part)
    has_cutoff = AMOUNT_BOUND.search(grounding_text) is not None
    has_range = AMOUNT_RANGE.search(grounding_text) is not None
    for field in ("scope", "comparison"):
        scope = arguments.get(field)
        if not scope:
            continue
        if not has_cutoff:
            scope.pop("amount", None)
        if not has_range:
            scope.pop("amount_range", None)
    if arguments.get("comparison") == {}:
        arguments["comparison"] = None

    try:
        grounded = ground_query(arguments, question, context, months, available_values)
        return StatementQuery.model_validate(grounded)
    except (TypeError, ValueError):
        return None


def start_local_ollama(base_url: str) -> None:
    bundled = PROJECT_DIR / ".ollama" / "ollama"
    executable = str(bundled) if bundled.is_file() else shutil.which("ollama")
    if not executable:
        raise AgentError("Install Ollama, then try again. Download it from ollama.com/download.")

    address = urlsplit(base_url)
    host = f"[{address.hostname}]" if ":" in address.hostname else address.hostname
    ollama_host = f"{host}:{address.port or 11434}"
    environment = dict(os.environ, OLLAMA_HOST=ollama_host, OLLAMA_NO_CLOUD="1")
    if bundled.is_file():
        environment["OLLAMA_MODELS"] = str(PROJECT_DIR / ".ollama" / "models")
    log_path = PROJECT_DIR / ".ollama" / "server.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = log_path.open("ab")
    try:
        try:
            subprocess.Popen(
                [executable, "serve"],
                cwd=PROJECT_DIR,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as error:
            raise AgentError(f"Could not start Ollama: {error}") from error
    finally:
        log.close()


async def read_with_filesystem_mcp(csv_path: Path) -> str:
    executable = PROJECT_DIR / "node_modules" / ".bin" / "mcp-server-filesystem"
    node = shutil.which("node")
    if not node or not executable.is_file():
        raise AgentError("Install Node.js 24 or later and run npm ci to set up Filesystem MCP.")
    client = MultiServerMCPClient({
        "filesystem": {
            "transport": "stdio",
            "command": node,
            "args": [str(executable), "--read-only", "--confine-roots", str(csv_path.parent)],
        },
    })
    async with client.session("filesystem") as session:
        result = await session.call_tool("read_text_file", {"path": str(csv_path)})
    content = (result.structuredContent or {}).get("content")
    if result.isError or not isinstance(content, str):
        raise AgentError("Filesystem MCP could not read the selected CSV.")
    return content


@asynccontextmanager
async def audit_tools(statement: Path):
    with TemporaryDirectory(prefix="finsight-") as folder:
        workspace = Path(folder)
        source = workspace / "input"
        source.mkdir()
        selected = source / "statement.csv"
        data = statement.read_bytes()
        # Check the encoding before Node reads the file as text.
        data.decode("utf-8-sig")
        selected.write_bytes(data)
        snapshot = workspace / "statement.csv"
        snapshot.write_bytes((await read_with_filesystem_mcp(selected)).encode("utf-8"))
        transactions = read_statement(snapshot)
        months = sorted({transaction.date.isoformat()[:7] for transaction in transactions})

        client = MultiServerMCPClient({
            "audit": {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.agent.mcp_server", str(snapshot)],
                "cwd": str(PROJECT_DIR),
            },
        })
        async with client.session("audit") as session:
            yield await load_mcp_tools(session), months, transactions


def statement_value_inventory(transactions):
    return {
        "category": sorted({spending_category(row) for row in transactions if row.direction == "debit"}, key=str.casefold),
        "merchant": sorted({row.merchant or row.description for row in transactions}, key=str.casefold),
        "payment_method": sorted({row.payment_method for row in transactions if row.payment_method}, key=str.casefold),
        "account": sorted({row.account_label for row in transactions if row.account_label}, key=str.casefold),
        "transaction_kind": sorted({row.kind for row in transactions if row.kind}, key=str.casefold),
    }


def top_category_route(tool, transactions):
    async def answer_top_category(state):
        result = await call_audit_tool(tool, {})
        spending = json.loads(result.text)["spending"]["by_category"]
        if spending:
            largest = max(Decimal(amount) for amount in spending.values())
            tied = [category for category, amount in spending.items() if Decimal(amount) == largest]
            categories = ", ".join(tied)
            amount = f"₹{largest:,.2f}"
            if len(tied) == 1:
                answer = f"Your highest spending category was {categories} at {amount}."
            else:
                answer = f"Your highest spending categories were {categories}, at {amount} each."
        else:
            answer = "There was no spending in the selected statement."
        notes = [
            note for note in (
                inferred_category_note(transactions),
                uncategorized_spending_note(transactions),
            ) if note
        ]
        if notes:
            answer = f"{answer} {' '.join(notes)}"
        return {"messages": [*state["messages"], result, AIMessage(content=answer)]}

    return RunnableLambda(answer_top_category)


async def call_audit_tool(tool, arguments):
    return await tool.ainvoke({
        "type": "tool_call",
        "name": tool.name,
        "args": arguments,
        "id": str(uuid4()),
    })


def total_route(tool, arguments):
    async def answer_total(state):
        result = await call_audit_tool(tool, arguments)
        answer = format_total(json.loads(result.text))
        return {"messages": [*state["messages"], result, AIMessage(content=answer)]}

    return RunnableLambda(answer_total)


def ranking_route(tool, arguments):
    async def answer_ranking(state):
        result = await call_audit_tool(tool, {"query": arguments})
        answer = json.loads(result.text)["answer"]
        return {"messages": [*state["messages"], result, AIMessage(content=answer)]}

    return RunnableLambda(answer_ranking)


def flexible_route(model, tool, months, transactions, fallback):
    planner = model.with_structured_output(StatementQuery, method="json_schema", include_raw=True)
    values = statement_value_inventory(transactions)
    inventory = "\n".join(
        f"Available {field} values: {', '.join(labels[:40]) or 'none recorded'}."
        for field, labels in values.items()
    )

    async def answer_statement_query(state):
        question = state["messages"][-1].text.lower()
        mentioned = explicit_months(question)
        history = state["messages"][-7:] if FOLLOW_UP.search(question) else state["messages"][-1:]
        prompt = SystemMessage(content=(
            f"{QUERY_PROMPT}\nAvailable statement months: {', '.join(months)}."
            f"\nMonths explicitly named in the latest question: {', '.join(mentioned) or 'none'}."
            f"\nUse only these exact observed values for dataset-specific filters; if a requested value is absent, clarify instead of substituting another value.\n{inventory}"
        ))
        planned = await planner.ainvoke([prompt, *history])
        context = " ".join(str(message.text) for message in history if isinstance(message, HumanMessage))
        available_values = {
            "category": {spending_category(row) for row in transactions},
            "merchant": {row.merchant or row.description for row in transactions},
            "payment_method": {row.payment_method for row in transactions if row.payment_method},
            "account": {row.account_label for row in transactions if row.account_label},
            "transaction_kind": {row.kind for row in transactions if row.kind},
            "reference": {row.reference for row in transactions if row.reference},
        }
        query = recover_query_plan(planned, question, context, months, available_values)
        if query is None:
            clarification = "I couldn't map that question to a reliable statement query. Rephrase it with the amount, period, or transaction detail you want, and I'll try again."
            result = await call_audit_tool(tool, {"query": {
                "operation": "clarify", "metric": "spending", "clarification": clarification,
            }})
            return {"messages": [*state["messages"], result, AIMessage(content=clarification)]}
        arguments = ground_query(
            query.model_dump(mode="json", exclude_none=True), question, context, months, available_values
        )
        result = await call_audit_tool(tool, {"query": arguments})
        if result.status != "success":
            clarification = "I couldn't validate a safe query for that request. Please add the period or exact field you mean."
            failed = await call_audit_tool(tool, {"query": {
                "operation": "clarify", "metric": "spending", "clarification": clarification,
            }})
            return {"messages": [*state["messages"], failed, AIMessage(content=clarification)]}
        answer = json.loads(result.text)["answer"]
        return {"messages": [*state["messages"], result, AIMessage(content=answer)]}

    return RunnableLambda(answer_statement_query)


async def ask_statement(
    statement: Path, question: str | None, *, trace_sample: bool,
    _messages: list | None = None,
) -> int:
    if question is not None:
        clauses = split_compound_question(question)
        if len(clauses) > 1:
            return await answer_compound_statement(statement, clauses, trace_sample, _messages)

    model = await connect_ollama()
    session_id = str(uuid4())
    messages = _messages if _messages is not None else []
    async with audit_tools(statement) as (tools, months, transactions):
        prompt = f"{AUDIT_PROMPT}\nAvailable statement months: {', '.join(months)}."
        tools_by_name = {tool.name: tool for tool in tools}
        query_tool = tools_by_name["query_statement"]
        graph = create_agent(model, tools=[tool for tool in tools if tool != query_tool], system_prompt=prompt)
        general_route = flexible_route(model, query_tool, months, transactions, graph)
        available_values = statement_value_inventory(transactions)
        category_route = top_category_route(tools_by_name["categorize_csv"], transactions)
        if question is None:
            print("Ask about this statement. Enter 0 to go back.")
        while True:
            try:
                current_question = question if question is not None else input("\nYou: ").strip()
            except EOFError:
                return 0
            if current_question == "0":
                return 0
            if not current_question:
                continue
            if GREETING.fullmatch(current_question.strip()):
                greeting_answer = (
                    "Good morning! What would you like to know about your statement?"
                    if current_question.strip().casefold().startswith("good morning")
                    else "Hi! What would you like to know about your statement?"
                )
                print(f"\nFinSight: {greeting_answer}")
                if question is not None:
                    return 0
                continue
            clauses = split_compound_question(current_question)
            if len(clauses) > 1:
                await answer_compound_statement(statement, clauses, trace_sample, messages)
                continue
            normalized = " ".join(current_question.casefold().split()).rstrip("?!.,")
            previous_questions = " ".join(
                str(message.text) for message in messages[-7:]
                if isinstance(message, HumanMessage)
            )
            scope_context = previous_questions if FOLLOW_UP.search(normalized) else ""
            unsupported_reason = unsupported_transaction_request(normalized, scope_context)
            if unsupported_reason:
                print(f"\nFinSight: {unsupported_reason}")
                print("Tools used: statement scope check")
                messages.extend([
                    HumanMessage(content=current_question), AIMessage(content=unsupported_reason),
                ])
                if question is not None:
                    return 0
                continue
            if not STATEMENT_CONTEXT.search(current_question) and not FOLLOW_UP.search(normalized):
                general_reply = await model.ainvoke([
                    SystemMessage(content=(
                        "You are FinSight, a friendly assistant for a financial statement app. "
                        "Answer in one or two complete, natural sentences. Do not show reasoning, "
                        "drafts, or analysis. Do not claim to know facts from the user's statement "
                        "unless you query its data. If the user asks for statement-specific "
                        "information, invite them to ask about a transaction, amount, or period. "
                        "Finish every answer with a complete sentence."
                    )),
                    HumanMessage(content=(
                        f"{current_question}\n/no_think"
                        if model.model.split(":")[0] == "qwen3" else current_question
                    )),
                ])
                answer = str(general_reply.content).rsplit("</think>", 1)[-1]
                answer = answer.split("<think>", 1)[0].strip()
                answer = re.sub(r"(?m)^\s*\*[^\n]*\*\s*$", "", answer).strip()
                if not answer:
                    answer = "Hi! What would you like to know?"
                print(f"\nFinSight: {answer}")
                print("Tools used: general conversation")
                messages.extend([HumanMessage(content=current_question), AIMessage(content=answer)])
                if question is not None:
                    return 0
                continue
            if question is None:
                print("Checking the statement...")
            previous_answer = str(messages[-1].text) if messages and isinstance(messages[-1], AIMessage) else ""
            profile_answer = statement_profile_answer(normalized, transactions, previous_answer)
            if profile_answer is not None:
                print(f"\nFinSight: {profile_answer}")
                print("Tools used: statement profile")
                messages.extend([HumanMessage(content=current_question), AIMessage(content=profile_answer)])
                if question is not None:
                    return 0
                continue
            # The Qwen3 Ollama template can still start a thinking block.
            model_question = (
                f"{current_question}\n/no_think" if model.model.split(":")[0] == "qwen3"
                else current_question
            )
            current_message = HumanMessage(content=model_question)
            inputs = [*messages, current_message]
            try:
                arguments = total_arguments(normalized, months)
            except PeriodError as error:
                print(f"\nFinSight: {error}")
                if question is not None:
                    return 1
                continue
            route = general_route
            comparison = comparison_arguments(normalized, months, available_values)
            ranking = whole_statement_rank(normalized)
            group_question = group_clarification(normalized)
            if group_question:
                route = ranking_route(query_tool, {
                    "operation": "clarify", "metric": "spending",
                    "clarification": group_question,
                })
            elif comparison is not None:
                route = ranking_route(query_tool, comparison)
            elif re.search(r"\b(?:each|every|per|monthly|month by month|by month)\b", normalized) and re.search(r"\bmonths?\b", normalized):
                route = ranking_route(query_tool, {
                    "operation": "breakdown", "metric": "spending", "scope": {},
                    "group_by": "month", "rank_direction": "none",
                    "include_all_groups": True,
                })
            elif arguments is not None:
                route = total_route(tools_by_name["monthly_burn"], arguments)
            elif ranking is not None:
                route = ranking_route(query_tool, ranking)
            elif TOP_CATEGORY_QUESTION.fullmatch(normalized):
                route = category_route
            answered = False
            try:
                with tracing_context(enabled=False):
                    result = await run_with_trace(
                        route, inputs, session_id=session_id, trace_sample=trace_sample
                    )
            except GraphRecursionError:
                print("FinSight reached the tool limit. Try asking about one month or topic.")
            except (ConnectionError, RequestError, ResponseError, TimeoutError) as error:
                raise AgentError(f"Ollama could not answer: {error}") from error
            else:
                tool_results = [
                    message for message in result["messages"][len(inputs):]
                    if isinstance(message, ToolMessage) and message.status == "success"
                ]
                # Some Qwen responses put a draft and a closing tag in the answer text.
                final_message = result["messages"][-1]
                answer = str(final_message.text).rsplit("</think>", 1)[-1]
                answer = answer.split("<think>", 1)[0].strip()
                if tool_results:
                    if not answer or final_message.response_metadata.get("done_reason") == "length":
                        answer = "\n".join(
                            format_total(json.loads(message.text)) if message.name == "monthly_burn"
                            else str(message.text)
                            for message in tool_results
                        )
                    messages.extend([current_message, AIMessage(content=answer)])
                    print(f"\nFinSight: {answer}")
                    used_tools = dict.fromkeys(message.name for message in tool_results)
                    print(f"Tools used: {', '.join(used_tools)}")
                    answered = True
                else:
                    print(
                        "FinSight couldn't choose an audit tool. "
                        "Try 'Where did I spend the most?' or 'How much did I spend in November?'"
                    )
            if question is not None:
                return 0 if answered else 1


async def answer_compound_statement(
    statement: Path, clauses: list[str], trace_sample: bool,
    messages: list | None = None,
) -> int:
    """Answer independent clauses separately, then show all results together."""
    conversation = messages if messages is not None else []
    answers = []
    used_tools = []
    exit_codes = []
    for clause in clauses:
        captured = StringIO()
        with redirect_stdout(captured):
            exit_code = await ask_statement(
                statement, clause, trace_sample=trace_sample, _messages=conversation,
            )
        exit_codes.append(exit_code)
        current_answer = []
        for line in captured.getvalue().splitlines():
            if line.startswith("FinSight: "):
                if current_answer:
                    answers.append("\n".join(current_answer).strip())
                current_answer = [line.removeprefix("FinSight: ")]
            elif line.startswith("Tools used: "):
                if current_answer:
                    answers.append("\n".join(current_answer).strip())
                    current_answer = []
                for tool_name in line.removeprefix("Tools used: ").split(", "):
                    if tool_name not in used_tools:
                        used_tools.append(tool_name)
            elif current_answer:
                current_answer.append(line)
        if current_answer:
            answers.append("\n".join(current_answer).strip())

    if answers:
        formatted = [
            "- " + answer.replace("\n", "\n  ")
            for answer in answers
        ]
        print("\nFinSight: " + "\n".join(formatted))
    else:
        print("FinSight couldn't answer the compound question. Ask each part separately.")
    if used_tools:
        print(f"Tools used: {', '.join(used_tools)}")
    return 0 if all(code == 0 for code in exit_codes) else 1
