# Milestone 03 · Evaluation and demo

**Status: Complete**

## Goal

Check the calculations, save reviewable evidence, and show how FinSight works.

## Evaluation results

- The reviewed evaluation set has 12 questions with expected results and query plans.
- The local calculation evaluation passed **12/12** cases.
- It checks one duplicate group, the two transaction rows in that group, and the one extra repeated row as separate numeric values.
- A Langfuse dataset run scored **1.00** for exact-result match and field accuracy.
- The separate Qwen3 4B run passed **44/44** saved natural-language question cases; its result is in the [model-check summary](../Evaluation/model-check-summary.json).
- The [failure case](../Evaluation/failure_case.md) describes an incorrect peak-day answer and the change made to fix it.
- The saved model trace shows a combined-filter question that returned **₹1,600.00**. The answer disclosed that its category was inferred.

The Langfuse scores check the calculations after a query plan is supplied. They do not prove that the model can interpret every question or every CSV format.

## Trace evidence

The [trace folder](../Documentation/Tracing/README.md) contains two sample traces and the experiment summary. They use the synthetic statement, not a user's personal CSV.

## Demo

The [project demo on Google Drive](https://drive.google.com/file/d/10JBXLfFhqTkj-9SqMtRgKIxuoarTSRRw/view?usp=sharing) shows the CSV audit, agent answers, trace, evaluation, and known limits. Its [walkthrough notes](../Demonstration/walkthrough.md) describe the recording. Keep Drive sharing set so reviewers with the link can view it, as the assignment requires.
