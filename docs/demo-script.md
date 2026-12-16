# 10-minute demo outline

Use the bundled synthetic statement throughout the recording. Do not show personal financial data or secrets from `.env`.

| Time | Show and explain |
| --- | --- |
| 0:00–1:00 | Introduce the Agent track, the expense-auditing problem, and the local-first design. |
| 1:00–2:30 | Show the CSV template and explain the four required fields plus useful optional fields. |
| 2:30–4:00 | Run the sample audit. Point out spending, credits, categories, duplicate candidates, and the refund. |
| 4:00–6:30 | Ask the agent for November spending, a category breakdown, and a combined-filter question. Show the selected tool and the result from the statement. |
| 6:30–7:30 | Show how unclear or unsupported requests are handled, and explain the limits of category inference and missing columns. |
| 7:30–8:30 | Show the Langfuse sample trace, including the model/tool steps, tags, and session. |
| 8:30–9:30 | Run `python eval/run_eval.py` and explain what its 12 deterministic cases cover. |
| 9:30–10:00 | Summarize supported CSVs, known limits, and the next improvements. |

The current walkthrough is a narrated 10-minute video built from verified sample outputs and synthetic data. Re-render it on macOS with `python3 scripts/render_demo.py` (requires Pillow and ffmpeg). The voice is computer-generated. The MP4 is stored at `docs/finsight-demo.mp4` and linked from the README. Upload it to a shareable location only if the assignment requires an external video link. Keep the trace evidence in `docs/langfuse-traces/`.
