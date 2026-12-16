# Data sources

FinSight needs transaction rows to total spending and group purchases. To check its category and duplicate logic, the project also needs examples with known labels.

## Public datasets reviewed

| Dataset | What it contains | How it may help | Notes |
| --- | --- | --- | --- |
| [Kaggle: UPI Transactions 2024](https://www.kaggle.com/datasets/skullagos5246/upi-transactions-2024-dataset) | Synthetic Indian UPI transactions. | May help review UPI fields and transaction patterns. | A mirror lists a CC0 license, but the Kaggle page did not show a file preview during review. The schema and duplicate labels were not checked. |
| [Hugging Face: Personal FinanceDataset](https://huggingface.co/datasets/Krishnan15/Personal_FinanceDataset) | 8,000 INR debit rows with dates, descriptions, amounts, categories, and payment methods. | Could help check category totals and monthly spending. | It has no credits or transaction references, and the dataset card does not list a license. |
| [Hugging Face: Synthetic Indian Bank Transaction Narrations](https://huggingface.co/datasets/Sumeetgpt/indian-transaction-categorization-synthetic) | 970 synthetic descriptions and category labels across 21 categories. | Could help check category handling for Indian bank descriptions. | The dataset lists an MIT license. It has two columns, so it is not a full statement. |
| [GitHub: UPI Statement Analyzer](https://github.com/mohankumarbm04/upi-statement-analyzer) | A project README describing a synthetic statement and bank CSV headers. | May help review common statement layouts. | Reuse rights for its sample were not verified. |

These sources were reviewed as references. Their files are not included in this project.

## Sample used in Milestone 01

The [sample statement](../Dataset/sample_transactions.csv) is an original synthetic INR dataset. It has 22 rows across three months and no real account details.

It includes:

- A repeated transaction row.
- Two same-price purchases that are legitimate separate transactions.
- Salary deposits.
- A partial refund linked to a purchase.
- A transfer between the user's own accounts.

The [CSV guide](../Dataset/README.md) explains the columns and expected totals. The sample is used to check that FinSight does not confuse the repeated row with legitimate same-price purchases.
