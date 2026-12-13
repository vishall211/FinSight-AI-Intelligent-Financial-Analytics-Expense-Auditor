# Data sources for FinSight AI

FinSight needs an Indian statement CSV that it can categorize and summarize by month. It also needs known examples of duplicate charges and legitimate repeat purchases so the evaluation can check whether the auditor tells them apart.

## Public datasets reviewed

| Source | What it offers | How it fits |
| --- | --- | --- |
| [Kaggle: UPI Transactions 2024](https://www.kaggle.com/datasets/skullagos5246/upi-transactions-2024-dataset) | Synthetic Indian UPI activity. The [listing mirror](https://nichedb.dev/i/752407153) records a CC0 license. | Useful for UPI fields and transaction patterns. The Kaggle listing did not expose a file preview during this review, so the CSV schema and duplicate labels remain unverified. |
| [Hugging Face: Personal FinanceDataset](https://huggingface.co/datasets/Krishnan15/Personal_FinanceDataset) | 8,000 INR debit entries with dates, descriptions, amounts, categories, and payment methods including UPI. | The closest ready-made CSV for category and monthly totals. It lacks credits and transaction references, and the card does not list a license. |
| [Hugging Face: Synthetic Indian Bank Transaction Narrations](https://huggingface.co/datasets/Sumeetgpt/indian-transaction-categorization-synthetic) | 970 synthetic narration and category pairs across 21 categories. MIT license. | Best public reference for Indian statement descriptions and category labels. Its two columns support category checks. |
| [GitHub: UPI Statement Analyzer](https://github.com/mohankumarbm04/upi-statement-analyzer) | The README describes a synthetic statement and lists bank CSV headers such as Date, Narration, Debit, and Credit. | Useful as a reference for statement layouts. Reuse rights for the sample were not verified. |

## Dataset used in Milestone 01

The [sample statement](../data/sample_transactions.csv) is an original synthetic INR dataset. It covers three months and uses one amount column with a debit or credit type. The [CSV guide](../data/README.md) records the expected results separately.

The sample includes one repeated row, legitimate same-price purchases, salary, a linked refund, and a transfer between accounts. The public datasets above were reviewed as references and are not included in the repository.
