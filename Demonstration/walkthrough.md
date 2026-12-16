# Demo outline · 10 minutes

Use the bundled synthetic statement for the whole demo. Do not show personal financial information or values from `.env`.

| Time | What to show |
| --- | --- |
| 0:00–1:00 | Introduce the Agent track, the expense-audit problem, and the local setup. |
| 1:00–2:30 | Show the CSV template and explain the four required columns and useful optional columns. |
| 2:30–4:00 | Run the sample audit. Point out spending, credits, categories, possible duplicates, and the refund. |
| 4:00–6:30 | Ask about November spending, category totals, and one question with several filters. Show the result and selected tool. |
| 6:30–7:30 | Show how FinSight handles unclear questions, missing columns, and inferred categories. |
| 7:30–8:30 | Show the sample Langfuse trace, including its model and tool steps, tags, and session. |
| 8:30–9:30 | Run the local evaluation and explain what its 12 cases check. |
| 9:30–10:00 | Review the supported CSVs, limits, and possible next improvements. |

## About the video

The [recorded demo](finsight-demo.mp4) follows this outline. It uses synthetic data and computer-generated narration.

To rebuild it on macOS, install Pillow and ffmpeg, then run:

```sh
python3 scripts/render_demo.py
```

The script writes the video to `Demonstration/finsight-demo.mp4`. The assignment requests an accessible Drive link; the project currently keeps the video locally and does not configure Drive sharing. Sample trace files are in [Documentation/Tracing](../Documentation/Tracing/).
