# Transaction CSV guide

Start with [the upload template](transaction_template.csv) and add one row per transaction. [The sample statement](sample_transactions.csv) shows how to enter purchases, salary, refunds, and transfers between your accounts.

For a basic statement, these four columns are enough:

```csv
date,description,amount,type
2026-11-20,Book Lane purchase,799.00,debit
```

Copy optional values from your statement when available. The transaction reference is the most useful extra field for spotting repeats. Time and account labels add context when comparing similar payments. Use `transaction_kind` to identify refunds and transfers between your own accounts.

## Columns

| Column | Required value? | What to enter |
| --- | --- | --- |
| `date` | Yes | Transaction date in `YYYY-MM-DD` format, for example `2026-11-20`. |
| `description` | Yes | The bank narration or a short description, such as `Book Lane purchase`. FinSight uses it to categorize spending. |
| `amount` | Yes | A positive INR amount with up to two decimal places, such as `799.00`. Leave out currency symbols and thousands separators. |
| `type` | Yes | Use `debit` for money out or `credit` for money in, including refunds. |
| `reference` | No | The bank or UPI transaction reference. Keep it as text so leading zeros stay intact. Leave the cell blank if the statement has no reference. |
| `transaction_time` | No | Local statement time in 24-hour `HH:MM:SS` format. It helps distinguish two otherwise similar purchases on the same day. |
| `merchant` | No | Merchant name if the export provides it. It makes category and merchant summaries easier when the description is noisy. |
| `payment_method` | No | How the payment was made. Use `upi`, `card`, `bank_transfer`, `autopay`, `cash`, `cheque`, or `other`. |
| `account_label` | No | A nickname like `Main` or `Savings`. Use a consistent label on every row if you combine exports from multiple accounts. |
| `currency` | No | Use `INR` for rupees. A blank value means INR. Version 1 supports INR statements. |
| `transaction_kind` | No | Use `purchase`, `income`, `refund`, `reversal`, `internal_transfer`, `fee`, or `other`. Use `internal_transfer` for moves between your own accounts. |
| `related_reference` | No | The original purchase reference on a refund or reversal, if your statement gives it. The refund or reversal keeps its own `reference`. |

Save the file as a comma-separated UTF-8 CSV. The first four headers are enough for a basic statement. Leave optional fields blank or omit their columns when the export lacks them. If the bank exports separate debit and credit columns, copy the amount from the filled column and use its name as the transaction type. FinSight assigns spending categories during the audit. Use account nicknames and leave account numbers, card numbers, and UPI IDs out of the file.

## What the sample covers

The sample has 22 synthetic transactions across three months. It contains no real account data. September includes a repeated subscription row. October includes two same-price café purchases with different references and times, plus a purchase with sparse data. November includes a partial refund linked to its purchase and both sides of a transfer between accounts.

The audit reports raw debits and credits separately. Gross spending adds debits and excludes rows explicitly marked as internal transfers. Refunds remain credits, and flagged debit rows stay in the spending total for review. If the transaction kind is blank, the debit stays in gross spending. A refund or reversal links to the original purchase when its related reference identifies one matching debit.

| Month | Raw debits | Raw credits | Gross spending |
| --- | ---: | ---: | ---: |
| September 2026 | ₹2,998.50 | ₹50,000.00 | ₹2,998.50 |
| October 2026 | ₹2,975.25 | ₹50,000.00 | ₹2,975.25 |
| November 2026 | ₹5,623.50 | ₹52,200.00 | ₹3,623.50 |
| **Total** | **₹11,597.25** | **₹152,200.00** | **₹9,597.25** |

Expect one duplicate candidate group in the sample. The October café purchases have distinct references and should stay separate.
