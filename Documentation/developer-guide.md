# Developer guide

The main [README](../README.md) explains how to install and run FinSight. Use this page to repeat the project checks.

## Run the reviewed calculations

Run the 12 local cases:

```sh
.venv/bin/python Evaluation/run_local_eval.py
```

To send the same reviewed cases to Langfuse and score them, first set up `.env` using `.env.example`, then run:

```sh
.venv/bin/python Evaluation/run_eval.py
```

This checks calculations from supplied query plans. It does not check whether the model understood the original questions.

## Check agent and CSV behavior

Run the unit tests:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Generate transaction data and check calculations and CSV handling:

```sh
.venv/bin/python Evaluation/run_query_checks.py --rows 500
```

Check the saved natural-language examples with the local Ollama model:

```sh
.venv/bin/python Evaluation/run_query_checks.py --cases Evaluation/labeled_questions.csv
```

The latest saved-case run passed 44/44 questions with Qwen3 4B. Its summary is in [model-check-summary.json](../Evaluation/model-check-summary.json). This finite set is a regression check, not a guarantee for every question or dataset.

For more options, run:

```sh
.venv/bin/python Evaluation/run_query_checks.py --help
```

These checks cover the examples and generated cases. They cannot prove that every possible question or financial CSV will work.

## Rebuild the demo

On macOS, install Pillow and ffmpeg, then run:

```sh
python3 scripts/render_demo.py
```

The video is saved to `Demonstration/finsight-demo.mp4`.
