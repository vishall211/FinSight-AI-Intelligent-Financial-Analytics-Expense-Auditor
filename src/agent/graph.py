import json
import re
import shutil
import sys
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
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
from ..transactions import read_statement
from .questions import (
    FOLLOW_UP,
    PeriodError,
    explicit_months,
    format_total,
    ground_query,
    total_arguments,
    whole_statement_rank,
)
from .statement_query import StatementQuery


TOP_CATEGORY_QUESTION = re.compile(
    r"(?:where (?:did |do )?i (?:spend|spent|expend|ecpend) (?:the )?(?:most|more)"
    r"|(?:what|which) (?:is |was )?(?:my )?(?:top|highest) spending category"
    r"|which category (?:did |do )?i (?:spend|spent) (?:the )?most(?: (?:in|on))?)"
)


class AgentError(RuntimeError):
    """The agent cannot answer with the current setup."""


async def connect_ollama() -> ChatOllama:
    model, base_url = ollama_settings()
    try:
        await AsyncClient(host=base_url, timeout=10).show(model)
    except (ConnectionError, RequestError, TimeoutError) as error:
        raise AgentError("Start Ollama, then try again.") from error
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
        num_predict=384,
        client_kwargs={"timeout": 120},
    )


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
            yield await load_mcp_tools(session), months


def top_category_route(tool):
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


def flexible_route(model, tool, months, fallback):
    planner = model.with_structured_output(StatementQuery, method="json_schema", include_raw=True)

    async def answer_statement_query(state):
        question = state["messages"][-1].text.lower()
        mentioned = explicit_months(question)
        history = state["messages"][-7:] if FOLLOW_UP.search(question) else state["messages"][-1:]
        prompt = SystemMessage(content=(
            f"{QUERY_PROMPT}\nAvailable statement months: {', '.join(months)}."
            f"\nMonths explicitly named in the latest question: {', '.join(mentioned) or 'none'}."
        ))
        planned = await planner.ainvoke([prompt, *history])
        query = planned["parsed"]
        if query is None:
            return await fallback.ainvoke(state)
        context = " ".join(str(message.text) for message in history if isinstance(message, HumanMessage))
        arguments = ground_query(query.model_dump(mode="json", exclude_none=True), question, context)
        result = await call_audit_tool(tool, {"query": arguments})
        if result.status != "success":
            return await fallback.ainvoke(state)
        answer = json.loads(result.text)["answer"]
        return {"messages": [*state["messages"], result, AIMessage(content=answer)]}

    return RunnableLambda(answer_statement_query)


async def ask_statement(statement: Path, question: str | None, *, trace_sample: bool) -> int:
    model = await connect_ollama()
    session_id = str(uuid4())
    messages = []
    async with audit_tools(statement) as (tools, months):
        prompt = f"{AUDIT_PROMPT}\nAvailable statement months: {', '.join(months)}."
        tools_by_name = {tool.name: tool for tool in tools}
        query_tool = tools_by_name["query_statement"]
        graph = create_agent(model, tools=[tool for tool in tools if tool != query_tool], system_prompt=prompt)
        general_route = flexible_route(model, query_tool, months, graph)
        category_route = top_category_route(tools_by_name["categorize_csv"])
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
            if question is None:
                print("Checking the statement...")
            # The Qwen3 Ollama template can still start a thinking block.
            model_question = (
                f"{current_question}\n/no_think" if model.model.split(":")[0] == "qwen3"
                else current_question
            )
            current_message = HumanMessage(content=model_question)
            inputs = [*messages, current_message]
            normalized = " ".join(current_question.casefold().split()).rstrip("?!.,")
            try:
                arguments = total_arguments(normalized, months)
            except PeriodError as error:
                print(f"\nFinSight: {error}")
                if question is not None:
                    return 1
                continue
            route = general_route
            ranking = whole_statement_rank(normalized)
            if arguments is not None:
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
