# Langfuse trace evidence

This folder contains example traces from the bundled synthetic statement. Do not save traces from personal statements here. A trace may include questions, tool inputs, and results.

## Set up Langfuse

1. Create or open a Langfuse project.
2. Copy its public key, secret key, and base URL.
3. Copy `.env.example` to `.env` in the project folder.
4. Add the three Langfuse values to `.env`. Keep that file private; Git ignores it.
5. Make sure Ollama is running with the configured model and that the project dependencies are installed.

## Record a sample trace

From the project folder, run:

```sh
./finsight --ask 'How much did I spend at Fresh Basket by UPI for Groceries in November 2026?'
```

This question uses the bundled synthetic statement and model-based query planning. The `finsight-audit` trace should include a session ID and the `finsight` and `sample` tags.

The saved JSON files in this folder are sample evidence. Asking only for the November total uses a direct calculation route, so that trace has no model-generation span or token count.

## Run the Langfuse evaluation

First configure `.env`, then run:

```sh
.venv/bin/python Evaluation/run_eval.py
```

The script publishes the 12 reviewed synthetic cases to the `finsight-sample-statement-v1` dataset and records exact-result and field-accuracy scores. It calculates from query plans that have already been reviewed; it does not ask the model to interpret the questions. For separate Ollama checks, see [`run_query_checks.py`](../../Evaluation/run_query_checks.py).

## What the saved files show

- `sample-trace.json` shows a verified sample trace, including its session, tags, tool arguments, result, and final answer.
- `planner-trace.json` shows a model-planned question and the tool result. The answer notes that its category was inferred from transaction text.
- `experiment-summary.json` records the 12-case dataset run and its scores.
- The direct November-total route has no model-generation span. The planner trace shows the model and tool path.

Tracing is enabled only for the bundled sample when all three Langfuse settings are present.
