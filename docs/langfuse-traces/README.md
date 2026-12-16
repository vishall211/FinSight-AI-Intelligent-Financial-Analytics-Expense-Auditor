# Langfuse trace evidence

This folder is for trace evidence from the synthetic sample statement. Never save a trace from a personal statement here. Traces can include user questions, tool inputs, and tool results.

## Set up

1. Create or open a Langfuse project and copy its public key, secret key, and base URL.
2. Copy `.env.example` to `.env` in the repository root.
3. Fill in `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL`. Keep `.env` private; it is ignored by Git.
4. Confirm Ollama is running with the configured model and that dependencies are installed.

## Capture a sample trace

From the project folder, run:

```sh
./finsight --ask 'How much did I spend in November?'
```

This command uses the bundled synthetic statement. In Langfuse, open the new `finsight-audit` trace and confirm it includes the model and tool steps, has a session ID, and carries the `finsight` and `sample` tags. Save a screenshot showing the trace tree and its tool arguments/results in this folder. Also save a screenshot of the curated evaluation result from `eval/run_eval.py` or the applicable Langfuse evaluation view.

## Run the Langfuse dataset evaluation

Publish the 12 curated synthetic cases and run the exact-result experiment with:

```sh
.venv/bin/python eval/run_langfuse_eval.py
```

The script creates or updates the `finsight-sample-statement-v1` dataset, runs each case's validated query against the bundled statement, and records exact result and field-accuracy scores. This evaluates the deterministic calculation stage after a query plan is supplied. It does not call the language model to interpret those questions; the existing local model evaluator covers that separate step.

## Evidence status

- Local trace export is implemented and only enabled for the bundled sample when all three Langfuse settings are present.
- [sample-trace.json](sample-trace.json) records the verified sample trace, including its session, tags, tool arguments, result, and final answer.
- [planner-trace.json](planner-trace.json) records a verified model-planned question, query filters, model usage, successful tool result, and final answer. The answer discloses that the category was inferred from text.
- [experiment-summary.json](experiment-summary.json) records the verified 12-item dataset run and its exact-match scores.
- The November totals question used a deterministic route, so it produced no model-generation span or token count. The separate planner trace shows the model and tool path.
