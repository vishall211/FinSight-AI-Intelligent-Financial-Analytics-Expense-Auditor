# Milestone 04 · Interactive dashboard

**Status: Complete**

## Goal

Give users a browser dashboard for uploading a CSV, reviewing the audit, and asking the agent about the selected statement.

## What the dashboard includes

- Uses the sample statement until the user uploads a CSV.
- Shows a theme control in the page header for System, Light, or Dark appearance.
- Shows spending, recorded income, transaction count, and possible duplicate count.
- Charts spending by month and category, with a period filter.
- Lets the user search and filter transactions, then download the visible rows.
- Shows possible duplicates, refunds, and reversals for review.
- Sends questions to the existing local agent and displays the answer in the conversation.
- Removes temporary CSV copies after they are read.
- Can be opened from the terminal menu with option **4**, using the CSV selected there.

## Run it

On macOS:

```sh
.venv/bin/python -m streamlit run src/dashboard.py
```

On Windows:

```powershell
.\.venv\Scripts\python.exe -m streamlit run src/dashboard.py
```

Streamlit opens the dashboard in a browser. The agent chat needs Ollama and the configured local model.

The dashboard opens in Light mode. System follows the computer's appearance setting; Light and Dark use FinSight's own palettes.

You can also start `./finsight` on macOS and choose option **4**. On Windows, start the app with `.\.venv\Scripts\python.exe -m src.app` and choose option **4**.
