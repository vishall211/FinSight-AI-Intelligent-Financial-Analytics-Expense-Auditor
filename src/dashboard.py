import asyncio
import hashlib
import os
import re
from contextlib import redirect_stdout
from html import escape
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import altair as alt
import pandas as pd
import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage

from src.agent.graph import ask_statement
from src.audit import (
    build_report,
    inferred_category_note,
    spending_category,
    uncategorized_spending_note,
)
from src.transactions import StatementError, Transaction, read_statement


PROJECT_DIR = Path(__file__).resolve().parents[1]
SAMPLE_STATEMENT = PROJECT_DIR / "Dataset" / "sample_transactions.csv"


st.set_page_config(page_title="FinSight AI", layout="wide")

THEME_PALETTES = {
    "Light": {
        "background": "#f5f7f6",
        "surface": "#ffffff",
        "sidebar": "#edf2ef",
        "text": "#1f2933",
        "muted": "#5d6b64",
        "primary": "#187653",
        "border": "#dce5df",
        "soft": "#eff7f2",
    },
    "Dark": {
        "background": "#0e1117",
        "surface": "#171c24",
        "sidebar": "#121820",
        "text": "#f1f5f3",
        "muted": "#a8b3ad",
        "primary": "#73d4a5",
        "border": "#2a3440",
        "soft": "#1b2923",
    },
}


def apply_theme(theme_mode: str) -> None:
    palette = THEME_PALETTES.get(theme_mode)
    if palette:
        variables = "\n".join(
            f"--finsight-{name}: {value};" for name, value in palette.items()
        )
        theme_variables = f"""
            --background-color: {palette['background']} !important;
            --secondary-background-color: {palette['surface']} !important;
            --text-color: {palette['text']} !important;
            --primary-color: {palette['primary']} !important;
            {variables}
        """
    else:
        theme_variables = """
            --finsight-background: var(--background-color);
            --finsight-surface: var(--secondary-background-color);
            --finsight-sidebar: var(--secondary-background-color);
            --finsight-text: var(--text-color);
            --finsight-muted: color-mix(in srgb, var(--text-color) 72%, transparent);
            --finsight-primary: var(--primary-color);
            --finsight-border: color-mix(in srgb, var(--text-color) 14%, transparent);
            --finsight-soft: color-mix(in srgb, var(--primary-color) 8%, var(--secondary-background-color));
        """

    st.markdown(
        f"""
        <style>
        :root {{ {theme_variables} }}
        .stApp {{
            background: var(--finsight-background);
            color: var(--finsight-text);
        }}
        [data-testid="stHeader"] {{ background: transparent; }}
        [data-testid="stSidebar"] > div:first-child {{
            background: var(--finsight-sidebar);
            border-right: 1px solid var(--finsight-border);
        }}
        .block-container {{ padding-top: 1.8rem; padding-bottom: 3rem; max-width: 1500px; }}
        h1, h2, h3 {{ color: var(--finsight-text); letter-spacing: -0.025em; }}
        h1 {{ font-size: clamp(2rem, 4vw, 2.8rem); margin-bottom: 0.15rem; }}
        h2 {{ font-size: 1.35rem; }}
        [data-testid="stCaptionContainer"] {{ color: var(--finsight-muted); opacity: 1 !important; }}
        [data-testid="stMetric"] {{
            background: var(--finsight-surface);
            border: 1px solid var(--finsight-border);
            padding: 1.1rem 1.2rem;
            border-radius: 14px;
            min-height: 112px;
        }}
        [data-testid="stMetricLabel"] {{ color: var(--finsight-muted); }}
        [data-testid="stMetricValue"] {{
            color: var(--finsight-text); font-weight: 650;
            font-size: clamp(1.1rem, 1.9vw, 1.6rem); line-height: 1.2;
        }}
        [data-testid="stMetricValue"] [data-testid="stMarkdownContainer"] p {{
            white-space: normal; overflow: visible; text-overflow: clip;
        }}
        [data-testid="stFileUploaderDropzone"] {{
            background: var(--finsight-soft);
            border: 1px dashed var(--finsight-border);
            border-radius: 12px;
        }}
        [data-testid="stButton"] button,
        [data-testid="stDownloadButton"] button,
        [data-testid="stFileUploaderDropzone"] button,
        [data-testid="stSelectbox"] button {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
            border-color: var(--finsight-border) !important;
        }}
        [data-testid="stSelectbox"] input {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
        }}
        [data-testid="stTextInput"] input,
        [data-testid="stChatInput"] > div {{
            background: var(--finsight-surface) !important;
            border: 1px solid var(--finsight-border) !important;
            border-radius: 12px !important;
        }}
        [data-testid="stChatInput"] textarea {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
            border: 0 !important;
            box-shadow: none !important;
        }}
        [data-testid="stChatInput"] button {{
            color: var(--finsight-primary) !important;
            background: var(--finsight-soft) !important;
            border: 1px solid var(--finsight-border) !important;
            opacity: 1 !important;
        }}
        [data-testid="stChatInput"] button svg {{
            color: var(--finsight-primary) !important;
            fill: currentColor !important;
            stroke: currentColor !important;
            opacity: 1 !important;
        }}
        [data-testid="stTextInput"] input::placeholder,
        [data-testid="stChatInput"] textarea::placeholder {{
            color: var(--finsight-muted) !important;
            opacity: 1;
        }}
        [role="radiogroup"][aria-label="Appearance"] button {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
            border-color: var(--finsight-border) !important;
        }}
        [role="radiogroup"][aria-label="Appearance"] button[aria-checked="true"] {{
            background: var(--finsight-primary) !important;
            color: var(--finsight-background) !important;
        }}
        [role="listbox"], [role="option"] {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
        }}
        [data-testid="stTab"] {{
            color: var(--finsight-muted) !important; font-weight: 600; opacity: 1 !important;
        }}
        [data-testid="stTab"] p {{ color: inherit !important; }}
        [data-testid="stTab"][aria-selected="true"] {{
            color: var(--finsight-primary) !important;
        }}
        [data-testid="stTab"] .react-aria-SelectionIndicator {{
            background: var(--finsight-primary) !important;
        }}
        [data-testid="stLayoutWrapper"] {{ border-color: var(--finsight-border) !important; }}
        .finsight-table-wrap {{
            max-height: 520px; overflow: auto; border: 1px solid var(--finsight-border);
            border-radius: 12px; background: var(--finsight-surface);
        }}
        .finsight-table {{
            width: 100%; border-collapse: collapse; color: var(--finsight-text);
            background: var(--finsight-surface); font-size: 0.9rem;
        }}
        .finsight-table th {{
            position: sticky; top: 0; z-index: 1; text-align: left;
            background: var(--finsight-soft); color: var(--finsight-text);
            border: 0 !important; border-bottom: 1px solid var(--finsight-border) !important;
            padding: 0.7rem;
        }}
        .finsight-table td {{
            background: var(--finsight-surface); color: var(--finsight-text);
            border: 0 !important; border-bottom: 1px solid var(--finsight-border) !important;
            padding: 0.65rem 0.7rem;
        }}
        .finsight-table tr:last-child td {{ border-bottom: 0; }}
        [data-testid="stChatMessage"] {{
            background: var(--finsight-surface); border: 1px solid var(--finsight-border);
            border-radius: 14px; padding: 1rem; margin-bottom: 0.75rem;
            width: min(100%, 1050px); margin-left: auto; margin-right: auto;
            opacity: 1 !important;
        }}
        [data-testid="stChatMessage"] p,
        [data-testid="stChatMessage"] li,
        [data-testid="stChatMessage"] span {{ color: var(--finsight-text) !important; opacity: 1 !important; }}
        .st-key-agent-panel {{
            max-width: 1100px !important; width: 100%; margin: 1.5rem auto 0 !important;
            border: 1px solid var(--finsight-border) !important;
            border-radius: 18px !important; background: var(--finsight-surface) !important;
            padding: 1rem !important; position: relative !important;
            box-shadow: 0 8px 26px rgba(31, 41, 51, 0.06);
        }}
        .st-key-agent-panel > [data-testid="stLayoutWrapper"]:has(.st-key-agent-toolbar) {{
            position: absolute !important; right: 5rem; bottom: 1.8125rem;
            width: auto !important; min-height: 32px !important; z-index: 8;
        }}
        @media (min-width: 701px) {{
            .st-key-agent-panel {{
                height: min(784px, calc(100vh - 196px)) !important;
                min-height: min(604px, calc(100vh - 196px)) !important;
                box-sizing: border-box !important;
                display: flex !important; flex-direction: column !important;
            }}
            .st-key-agent-panel > [data-testid="stLayoutWrapper"]:has(.st-key-conversation-history) {{
                height: auto !important; min-height: 0 !important;
                max-height: none !important; overflow: hidden !important;
                flex: 1 1 0 !important;
            }}
            .st-key-agent-panel .st-key-conversation-history {{
                height: 100% !important; min-height: 140px !important;
                max-height: 560px !important;
            }}
            .st-key-agent-panel > .stElementContainer.st-key-chat_prompt {{
                flex: 0 0 auto !important; margin-top: auto !important;
                position: sticky !important; bottom: 0.75rem; z-index: 5;
            }}
        }}
        .st-key-agent-toolbar {{
            min-height: 32px; width: auto !important;
            display: flex; justify-content: center; align-items: center;
        }}
        .st-key-agent-toolbar [data-testid="stButton"] button {{
            width: auto; min-height: 32px; height: 32px; padding: 0 0.65rem;
            white-space: nowrap;
        }}
        .st-key-agent-suggestion-panel {{
            width: 100% !important; max-width: 850px !important; margin: 0 auto !important;
            border: 0 !important; border-radius: 0 !important;
            background: transparent !important; padding: 0 !important;
        }}
        .st-key-conversation-history {{
            border: 1px solid var(--finsight-border) !important;
            background: var(--finsight-soft) !important;
            border-radius: 14px !important; padding: 0.5rem !important;
            height: min(360px, calc(100vh - 360px)) !important;
            min-height: 220px !important;
            max-height: 360px !important;
            overflow-y: auto !important; overflow-x: hidden !important;
            overscroll-behavior-y: contain; scrollbar-gutter: stable;
        }}
        .st-key-agent-panel [data-testid="stChatMessage"] {{
            max-width: none; width: 100%; margin: 0; padding: 0.25rem 0;
            border: 0; background: transparent;
        }}
        .agent-heading {{
            display: flex; flex-direction: column; align-items: center; text-align: center;
            gap: 0.35rem; margin: 0.25rem 0 1rem;
        }}
        .agent-avatar {{
            display: grid; place-items: center; width: 2.8rem; height: 2.8rem;
            border-radius: 50%; background: var(--finsight-soft); font-size: 1.4rem;
        }}
        .agent-heading div {{ display: flex; flex-direction: column; gap: 0.2rem; }}
        .agent-heading strong {{ color: var(--finsight-text); font-size: 1.4rem; }}
        .agent-heading div span {{ color: var(--finsight-muted); font-size: 0.9rem; }}
        .agent-welcome {{
            display: flex; flex-direction: column; align-items: center; text-align: center;
            gap: 0.4rem; margin: 0.25rem auto 0.75rem; max-width: 950px; width: 100%;
            padding: 0.4rem; background: transparent;
        }}
        .agent-welcome strong {{ color: var(--finsight-text); font-size: 1.05rem; }}
        .agent-welcome span {{ color: var(--finsight-muted); max-width: 680px; }}
        .agent-suggestions {{ text-align: center; margin: 0.25rem 0 0.5rem; color: var(--finsight-muted); }}
        .agent-empty-chat {{
            min-height: 100%; display: grid; place-items: center; text-align: center;
            color: var(--finsight-muted); padding: 1rem;
        }}
        .chat-speaker {{
            color: var(--finsight-primary); font-size: 0.82rem;
            font-weight: 700; margin: 0; white-space: nowrap; display: inline;
        }}
        .st-key-agent-panel [class*="st-key-chat-question-"],
        .st-key-agent-panel [class*="st-key-chat-answer-"] {{
            display: grid !important;
            grid-template-columns: max-content minmax(0, 1fr);
            align-items: baseline; gap: 0.25rem 0.75rem !important;
        }}
        .st-key-agent-panel [class*="st-key-chat-turn-"] {{
            padding: 0.7rem 0 !important;
            border: 0 !important;
            border-bottom: 1px solid var(--finsight-border) !important;
            border-radius: 0 !important;
            background: transparent !important;
        }}
        .st-key-agent-panel [class*="st-key-chat-turn-"]:last-child {{
            border-bottom: 0 !important;
        }}
        .st-key-agent-panel [class*="st-key-chat-question-"] > [data-testid="stElementContainer"],
        .st-key-agent-panel [class*="st-key-chat-answer-"] > [data-testid="stElementContainer"] {{
            min-width: 0 !important; width: auto !important;
        }}
        .st-key-agent-panel [class*="st-key-chat-answer-"] > [data-testid="stElementContainer"]:has([data-testid="stCaptionContainer"]) {{
            grid-column: 2;
        }}
        .st-key-agent-panel [class*="st-key-chat-question-"] [data-testid="stMarkdownContainer"] p,
        .st-key-agent-panel [class*="st-key-chat-answer-"] [data-testid="stMarkdownContainer"] p {{
            margin: 0;
        }}
        .st-key-agent-panel [data-testid="stChatInput"] {{ max-width: 1050px; margin: 0 auto; }}
        .st-key-agent-panel [data-testid="stChatInput"] textarea {{ padding-right: 6rem !important; }}
        [data-testid="stAlert"] {{
            background: var(--finsight-soft);
            border-color: var(--finsight-border);
            color: var(--finsight-text);
        }}
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"],
        [data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {{
            background: transparent !important;
            color: var(--finsight-text) !important;
        }}
        [data-testid="stVerticalBlockBorderWrapper"] {{
            background: var(--finsight-surface) !important;
            border-color: var(--finsight-border) !important;
        }}
        [data-testid="stVerticalBlockBorderWrapper"] > div {{
            background: var(--finsight-surface) !important;
        }}
        [data-testid="stExpander"] details,
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary:hover,
        [data-testid="stExpander"] [data-testid="stExpanderDetails"] {{
            background: var(--finsight-surface) !important;
            color: var(--finsight-text) !important;
            border-color: var(--finsight-border) !important;
        }}
        [data-testid="stExpander"] summary svg,
        [data-testid="stExpander"] summary p {{
            color: var(--finsight-text) !important;
            fill: var(--finsight-text) !important;
        }}
        [data-testid="stAlert"] > div {{
            background: var(--finsight-soft) !important;
            color: var(--finsight-text) !important;
        }}
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] span {{ color: var(--finsight-text) !important; }}
        label[data-testid="stWidgetLabel"] {{
            color: var(--finsight-muted) !important; opacity: 1 !important;
        }}
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] label {{ color: var(--finsight-text); }}
        .finsight-eyebrow {{
            color: var(--finsight-primary); font-size: 0.75rem; font-weight: 700;
            letter-spacing: 0.12em; text-transform: uppercase; margin-bottom: 0.25rem;
        }}
        .finsight-intro {{
            color: var(--finsight-muted); font-size: 1rem; margin: 0.2rem 0 1.3rem 0;
        }}
        @media (max-width: 700px) {{
            .block-container {{ padding: 1rem 1rem 2rem 1rem; }}
            [data-testid="stMetric"] {{ min-height: 96px; padding: 0.8rem; }}
            .st-key-agent-panel {{ padding: 0.65rem !important; }}
            .agent-heading strong {{ font-size: 1.2rem; }}
            .st-key-conversation-history {{
                height: min(320px, calc(100vh - 300px)) !important;
                min-height: 200px !important;
                max-height: 320px !important;
            }}
        }}
        @media (max-width: 1100px) {{
            .st-key-metric-grid [data-testid="stColumn"] {{
                flex: 1 1 calc(50% - 0.5rem) !important;
                min-width: calc(50% - 0.5rem) !important;
            }}
            .st-key-chart-grid [data-testid="stColumn"] {{
                flex: 1 1 100% !important;
                min-width: 100% !important;
            }}
        }}
        @media (max-width: 600px) {{
            .st-key-metric-grid [data-testid="stColumn"],
            .st-key-statement-header [data-testid="stColumn"] {{
                flex: 1 1 100% !important;
                min-width: 100% !important;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def read_uploaded_statement(content: bytes) -> list[Transaction]:
    """Write upload bytes briefly so the existing CSV reader can validate them."""
    with TemporaryDirectory(prefix="finsight-dashboard-") as folder:
        statement = Path(folder) / "statement.csv"
        statement.write_bytes(content)
        return read_statement(statement)


def transaction_frame(transactions: list[Transaction]) -> pd.DataFrame:
    rows = []
    for transaction in transactions:
        rows.append({
            "Date": transaction.date,
            "Description": transaction.description,
            "Merchant": transaction.merchant or "Unspecified",
            "Category": spending_category(transaction),
            "Amount (₹)": transaction.amount_paise / 100,
            "Type": transaction.direction.title(),
            "Transaction kind": transaction.kind or "Unspecified",
            "Payment method": transaction.payment_method or "Unspecified",
            "Account": transaction.account_label or "Unspecified",
            "Line": transaction.line,
        })
    return pd.DataFrame(rows)


def answer_question(content: bytes, question: str, history: list) -> tuple[str, str]:
    """Run the existing agent once and return its answer and tool names."""
    with TemporaryDirectory(prefix="finsight-dashboard-") as folder:
        statement = Path(folder) / "statement.csv"
        statement.write_bytes(content)
        output = StringIO()
        with redirect_stdout(output):
            asyncio.run(ask_statement(
                statement, question, trace_sample=False, _messages=history,
            ))

    answer = []
    tools = ""
    collecting = False
    for line in output.getvalue().splitlines():
        if line.startswith("FinSight: "):
            answer = [line.removeprefix("FinSight: ")]
            collecting = True
        elif line.startswith("Tools used: "):
            tools = line.removeprefix("Tools used: ")
            collecting = False
        elif collecting:
            answer.append(line)

    response = "\n".join(answer).strip()
    if not response:
        response = output.getvalue().strip() or "FinSight could not answer that question. Try asking about a value in the statement."
    return response, tools


def explain_agent_error(error: Exception) -> str:
    """Show the underlying cause when an async task group wraps an error."""
    causes = []
    pending = [error]
    while pending:
        current = pending.pop()
        nested = getattr(current, "exceptions", ())
        if nested:
            pending.extend(reversed(nested))
        else:
            message = str(current).strip()
            if message and message not in causes:
                causes.append(message)
    return "; ".join(causes) or str(error)


def queue_chat_question() -> None:
    """Put the submitted question at the top before the agent starts answering."""
    question = st.session_state.get("chat_prompt", "").strip()
    if not question:
        return

    st.session_state.pending_context = [
        HumanMessage(content=entry["content"]) if entry["role"] == "user"
        else AIMessage(content=entry["content"])
        for entry in st.session_state.chat_history
    ]
    st.session_state.chat_history.append({"role": "user", "content": question})
    st.session_state.pending_question = question


def money(value: str) -> str:
    return f"₹{float(value):,.2f}"


def show_transaction_table(frame: pd.DataFrame) -> None:
    """Render a theme-aware HTML table instead of Streamlit's fixed-theme canvas."""
    st.markdown(
        f'<div class="finsight-table-wrap">{frame.to_html(index=False, escape=True, classes="finsight-table", border=0)}</div>',
        unsafe_allow_html=True,
    )


def show_spending_chart(
    labels: list[str], amounts: list[float], theme_mode: str, *, horizontal: bool = False,
) -> None:
    chart_data = pd.DataFrame({"Label": labels, "Amount": amounts})
    palette = THEME_PALETTES.get(theme_mode)
    if not palette:
        st.bar_chart(chart_data.set_index("Label"))
        return

    axis_style = {
        "labelColor": palette["muted"],
        "titleColor": palette["muted"],
        "gridColor": palette["border"],
        "domainColor": palette["border"],
        "tickColor": palette["border"],
    }
    if horizontal:
        x_axis = alt.X("Amount:Q", title=None, axis=alt.Axis(**axis_style, format=",.0f"))
        y_axis = alt.Y("Label:N", title=None, sort="-x", axis=alt.Axis(**axis_style, labelLimit=160))
    else:
        x_axis = alt.X("Label:N", title=None, axis=alt.Axis(**axis_style, labelAngle=0))
        y_axis = alt.Y("Amount:Q", title=None, axis=alt.Axis(**axis_style, format=",.0f"))

    chart = (
        alt.Chart(chart_data)
        .mark_bar(color=palette["primary"], cornerRadius=5)
        .encode(
            x=x_axis,
            y=y_axis,
            tooltip=[
                alt.Tooltip("Label:N", title="Period" if not horizontal else "Category"),
                alt.Tooltip("Amount:Q", title="Spending", format=",.2f"),
            ],
        )
        .properties(height=280, background=palette["surface"])
        .configure_view(stroke=None)
        .configure_axis(**axis_style)
    )
    st.altair_chart(chart, width="stretch", theme=None)


def main() -> None:
    st.markdown('<div class="finsight-eyebrow">Personal finance · transaction audit</div>', unsafe_allow_html=True)
    st.title("FinSight AI")
    intro_column, theme_column = st.columns([4, 1.2])
    with intro_column:
        st.markdown(
            '<p class="finsight-intro">See where your money goes by month, category, or merchant. Review possible duplicates and refunds, then ask FinSight about your transactions.</p>',
            unsafe_allow_html=True,
        )
    with theme_column:
        theme_mode = st.segmented_control(
            "Appearance",
            ["System", "Light", "Dark"],
            default="Light",
            key="dashboard_theme",
        )
    apply_theme(theme_mode or "Light")

    with st.sidebar:
        st.header("Your statement")
        uploaded_file = st.file_uploader("Upload a transaction CSV", type=["csv"])
        if uploaded_file:
            csv_content = uploaded_file.getvalue()
            statement_name = uploaded_file.name
            st.success(f"Loaded {statement_name}")
        else:
            initial_statement = os.environ.get("FINSIGHT_INITIAL_CSV")
            if initial_statement:
                selected_path = Path(initial_statement).expanduser()
                try:
                    csv_content = selected_path.read_bytes()
                except OSError as error:
                    st.error(f"Could not open the selected CSV: {error}")
                    st.stop()
                statement_name = selected_path.name
                st.info(f"Using the CSV selected in the FinSight menu: {statement_name}")
            else:
                csv_content = SAMPLE_STATEMENT.read_bytes()
                statement_name = "Sample statement"
                st.info("Showing the sample statement. Upload a CSV to view your own data.")
        st.caption("Your file is processed locally and the temporary working copy is removed after use.")
        st.download_button(
            "Download CSV template",
            data=(PROJECT_DIR / "Dataset" / "transaction_template.csv").read_bytes(),
            file_name="transaction_template.csv",
            mime="text/csv",
            width="stretch",
        )

    try:
        transactions = read_uploaded_statement(csv_content)
    except (StatementError, UnicodeDecodeError) as error:
        st.error(f"This CSV could not be read: {error}")
        st.markdown("Start with the **CSV template** and see the CSV guide for supported columns and formats.")
        st.stop()

    report = build_report(transactions)
    totals = report["totals"]
    frame = transaction_frame(transactions)
    months = list(report["months"])
    statement_fingerprint = hashlib.sha256(csv_content).hexdigest()
    if st.session_state.get("statement_fingerprint") != statement_fingerprint:
        st.session_state.statement_fingerprint = statement_fingerprint
        st.session_state.chat_history = []
        st.session_state.pending_question = None
        st.session_state.pending_context = []

    overview, transactions_tab, agent_tab = st.tabs(["Overview", "Transactions", "Ask FinSight"])
    with overview:
        with st.container(key="statement-header"):
            statement_column, period_column = st.columns([3, 1])
            with statement_column:
                st.caption(f"CURRENT STATEMENT · {statement_name} · {report['transaction_count']} transactions · INR")
            with period_column:
                chosen_month = st.selectbox("Period", ["All months", *months])
        if chosen_month == "All months":
            selected_transactions = transactions
            selected_rows = frame
            selected_totals = totals
            selected_duplicates = report["duplicate_candidates"]
        else:
            selected_transactions = [row for row in transactions if row.date.strftime("%Y-%m") == chosen_month]
            selected_rows = frame[frame["Date"].map(lambda value: value.strftime("%Y-%m") == chosen_month)]
            selected_totals = report["months"][chosen_month]
            month_lines = {row.line for row in selected_transactions}
            selected_duplicates = [
                group for group in report["duplicate_candidates"]
                if any(line in month_lines for line in group["lines"])
            ]

        with st.container(key="metric-grid"):
            metric_columns = st.columns(4)
            metric_columns[0].metric("Gross spending", money(selected_totals["gross_spending"]))
            metric_columns[1].metric("Recorded income", money(selected_totals["income"]))
            metric_columns[2].metric("Transactions", f"{len(selected_transactions):,}")
            metric_columns[3].metric("Possible duplicates", f"{len(selected_duplicates):,}")
        if float(selected_totals["unclassified_credits"]) > 0:
            st.caption(
                "Recorded income excludes "
                f"{money(selected_totals['unclassified_credits'])} in credits without a clear transaction label."
            )

        with st.container(key="chart-grid"):
            chart_columns = st.columns(2)
            monthly_values = {
                month: float(values["gross_spending"])
                for month, values in report["months"].items()
            }
            chart_monthly = monthly_values if chosen_month == "All months" else {chosen_month: monthly_values[chosen_month]}
            category_values = selected_totals["by_category"]
            with chart_columns[0]:
                with st.container(border=True):
                    st.subheader("Monthly spending")
                    if chart_monthly:
                        show_spending_chart(
                            list(chart_monthly),
                            [float(value) for value in chart_monthly.values()],
                            theme_mode or "System",
                        )
                    else:
                        st.info("No monthly spending is recorded for this period.")
            with chart_columns[1]:
                with st.container(border=True):
                    st.subheader("Spending by category")
                    if category_values:
                        show_spending_chart(
                            list(category_values),
                            [float(value) for value in category_values.values()],
                            theme_mode or "System",
                            horizontal=True,
                        )
                    else:
                        st.info("No debit spending is recorded for this period.")

        st.subheader("Review flags")
        with st.container(border=True):
            if selected_duplicates:
                st.warning(f"{len(selected_duplicates)} possible duplicate group(s) need a quick review.")
                for group in selected_duplicates:
                    lines = ", ".join(str(line) for line in group["lines"])
                    st.write(f"**{group['date']} · {money(group['amount'])} · lines {lines}** — {group['reason']}")
            else:
                st.success("No possible duplicate groups were found in this period.")

        refunds = [
            row for row in selected_transactions if row.kind in {"refund", "reversal"}
        ]
        with st.expander(f"Refunds and reversals ({len(refunds)})"):
            if refunds:
                show_transaction_table(
                    selected_rows[selected_rows["Transaction kind"].isin(["refund", "reversal"])],
                )
            else:
                st.write("No refunds or reversals are recorded for this period.")

        notes = []
        for note in (
            inferred_category_note(selected_transactions),
            uncategorized_spending_note(selected_transactions),
        ):
            if note:
                notes.append(note)
        if notes:
            st.info(" ".join(notes))

    with transactions_tab:
        st.subheader("Transaction details")
        search = st.text_input("Search description, merchant, or category", placeholder="For example, groceries")
        transaction_type = st.selectbox("Transaction type", ["All", "Debit", "Credit"])
        visible_rows = selected_rows
        if search:
            search_mask = visible_rows[["Description", "Merchant", "Category"]].astype(str).apply(
                lambda column: column.str.contains(re.escape(search), case=False, regex=True)
            ).any(axis=1)
            visible_rows = visible_rows[search_mask]
        if transaction_type != "All":
            visible_rows = visible_rows[visible_rows["Type"] == transaction_type]
        show_transaction_table(visible_rows)
        st.download_button(
            "Download filtered transactions",
            data=visible_rows.to_csv(index=False).encode("utf-8"),
            file_name="finsight_transactions.csv",
            mime="text/csv",
        )

    with agent_tab:
        with st.container(key="agent-panel", border=True):
            if "chat_history" not in st.session_state:
                st.session_state.chat_history = []
            if "pending_question" not in st.session_state:
                st.session_state.pending_question = None
            if "pending_context" not in st.session_state:
                st.session_state.pending_context = []
            st.markdown(
                f'''<div class="agent-heading">
                    <span class="agent-avatar">F</span>
                    <div><strong>Hello, I’m FinSight</strong>
                    <span>Your statement assistant · {escape(statement_name)}</span></div>
                </div>''',
                unsafe_allow_html=True,
            )
            with st.container(
                key="agent-toolbar",
                horizontal=True,
                horizontal_alignment="right",
                vertical_alignment="center",
                width="stretch",
            ):
                if st.session_state.chat_history and st.button(
                    "Clear chat", key="clear_chat", help="Clear chat history"
                ):
                    st.session_state.chat_history = []
                    st.session_state.pending_question = None
                    st.session_state.pending_context = []
                    st.rerun()
            suggested_questions = [
                ("💸 Total spending", "How much did I spend in total?"),
                ("📅 Monthly spending", "How much did I spend each month?"),
                ("📊 Spending breakdown", "Show my spending breakdown."),
                ("🧾 Possible duplicates", "Are there any possible duplicate charges?"),
                ("💰 Income", "How much income is recorded?"),
            ]
            with st.container(
                key="agent-suggestion-panel",
                border=True,
                horizontal=True,
                horizontal_alignment="center",
                wrap=True,
                gap="small",
                width="stretch",
            ):
                for index, (label, suggested_question) in enumerate(suggested_questions):
                    if st.button(label, key=f"suggest_{index}"):
                        st.session_state.chat_prompt = suggested_question
            with st.container(key="conversation-history", height=440, border=True):
                if not st.session_state.chat_history:
                    st.markdown(
                        '<div class="agent-empty-chat">Your conversation will appear here.</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    for index in range(0, len(st.session_state.chat_history), 2):
                        question_entry = st.session_state.chat_history[index]
                        answer_entry = (
                            st.session_state.chat_history[index + 1]
                            if index + 1 < len(st.session_state.chat_history)
                            else None
                        )
                        with st.container(key=f"chat-turn-{index}"):
                            with st.container(key=f"chat-question-{index}"):
                                st.markdown('<span class="chat-speaker">You : </span>', unsafe_allow_html=True)
                                st.markdown(question_entry["content"])
                            with st.container(key=f"chat-answer-{index}"):
                                st.markdown('<span class="chat-speaker">FinSight : </span>', unsafe_allow_html=True)
                                if answer_entry:
                                    st.markdown(answer_entry["content"])
                                elif question_entry["content"] == st.session_state.pending_question:
                                    st.markdown("Checking your statement...")
                                    try:
                                        answer, tools = answer_question(
                                            csv_content,
                                            st.session_state.pending_question,
                                            st.session_state.pending_context,
                                        )
                                    except Exception as error:
                                        answer = f"I couldn't run the agent: {explain_agent_error(error)}"
                                        tools = ""
                                    st.markdown(answer)
                                    st.session_state.chat_history.append({
                                        "role": "assistant", "content": answer, "tools": tools,
                                    })
                                    st.session_state.pending_question = None
                                    st.session_state.pending_context = []
                                    st.rerun()
            st.chat_input(
                "Message FinSight...",
                key="chat_prompt",
                on_submit=queue_chat_question,
            )


if __name__ == "__main__":
    main()
