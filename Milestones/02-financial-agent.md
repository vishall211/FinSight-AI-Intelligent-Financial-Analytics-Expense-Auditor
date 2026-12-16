# Milestone 02 · Financial agent

**Status: Complete**

## Goal

Let the user ask questions about the statement they selected.

## How it works

- Ollama runs Qwen3 4B on the user's computer and helps interpret the question.
- LangGraph runs the ReAct tool loop with three tools: `monthly_burn`, `categorize_csv`, and `find_duplicates`.
- Pandas calculates monthly and category summaries and selects rows for duplicate checks.
- A read-only Filesystem MCP server reads a temporary copy of the CSV.
- The local FastMCP server also registers `query_statement` for a separate structured query path with detailed filters.
- Python checks that query plan against the question and available statement values.
- The agent can ask for clarification or explain when the statement lacks the needed information.
- Optional Langfuse tracing is enabled only for the bundled synthetic statement.

## Checked examples

- “How much did I spend in November?” returns **₹3,623.50** from the monthly totals tool.
- A question asking for November spending at a specific merchant, using a specific payment method and category, returned **₹1,600.00** from the statement query tool.
- In that combined question, the category was inferred from transaction text, and the answer disclosed that uncertainty.
