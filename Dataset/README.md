# Transaction CSV guide

Start with the [CSV template](transaction_template.csv). Add one row for each transaction. The [sample statement](sample_transactions.csv) shows purchases, salary, refunds, and transfers between your own accounts.

The [SBI-style sample](SBI_Sample.csv) contains 5,000 synthetic transactions across 2025 and 2026. It follows the same columns and is provided for testing larger uploads. It is not a real bank statement and contains no real account data.

## The four basic columns

```csv
date,description,amount,type
2026-11-20,Book Lane purchase,799.00,debit
```

These fields are enough for a basic audit:

- `date`: when the transaction happened.
- `description`: the bank narration or a short description.
- `amount`: a positive amount in rupees.
- `type`: `debit` for money out or `credit` for money in.

## Other columns you can include

Add information from your statement when it is available. Leave a field blank or omit the column if your statement does not have it.

| Column | What to enter |
| --- | --- |
| `signed_amount` | An alternative to `amount` and `type`: negative for money out, positive for money in. |
| `reference` | The bank or UPI transaction reference. Keep it as text so leading zeros are kept. This is useful for checking duplicate charges. |
| `transaction_time` | Local time in `HH:MM:SS` format. This helps distinguish similar transactions on the same date. |
| `merchant` | The merchant name, if your statement provides one. |
| `category` | A category such as `Entertainment` or `Groceries`. FinSight uses this instead of guessing from the description. Use the same spelling throughout the file. |
| `payment_method` | The method shown in your statement, such as `upi`, `card`, or `cash`. Keep labels consistent. |
| `account_label` | A nickname such as `Main` or `Savings`. Use a consistent nickname if combining accounts. |
| `currency` | Use `INR`. A blank value is treated as INR. Version 1 supports INR only. |
| `transaction_kind` | A known type such as `purchase`, `salary`, `refund`, `reversal`, `internal_transfer`, or `fee`. FinSight keeps unfamiliar labels and treats unclear credits cautiously. |
| `related_reference` | The original purchase's reference, if supplied, for a refund or reversal. The refund still has its own `reference`. |

## Supported formats and safe handling

FinSight recognizes some common bank export headers, including `Transaction Date`, `Narration`, `Reference Number`, `Debit`, and `Credit`. It also accepts common date formats when they are clear.

Before uploading:

- Save the file as a comma-separated UTF-8 CSV.
- Use `YYYY-MM-DD` dates when possible. Change ambiguous dates before uploading.
- Enter amounts without currency symbols or thousands separators.
- If a row has separate debit and credit values, only one side should contain a nonzero amount.
- For unusual export headers, rename them to match the template.
- Use account nicknames. Do not include account numbers, card numbers, or UPI IDs.

If FinSight cannot safely understand a row or its direction, it reports an error instead of guessing. Category labels can be guessed from transaction descriptions when no category is supplied. Review inferred categories and `Uncategorized` before using category comparisons.

## How the sample is counted

The sample contains 22 synthetic transactions across three months. It has no real account information. It includes a repeated subscription, two legitimate same-price café purchases with different references and times, a sparse transaction, a linked partial refund, and a transfer between accounts.

- **Raw debits and credits** show all money out and in.
- **Gross spending** adds debits, but leaves out transactions marked `internal_transfer`.
- **Refunds** remain credits and are not subtracted from gross spending.
- **Unlabeled debits** stay in gross spending.
- **Refund links** are shown when `related_reference` points to one matching purchase.
- **Possible duplicates** are flags for review; the October café purchases should remain separate.

| Month | Raw debits | Raw credits | Gross spending |
| --- | ---: | ---: | ---: |
| September 2026 | ₹2,998.50 | ₹50,000.00 | ₹2,998.50 |
| October 2026 | ₹2,975.25 | ₹50,000.00 | ₹2,975.25 |
| November 2026 | ₹5,623.50 | ₹52,200.00 | ₹3,623.50 |
| **Total** | **₹11,597.25** | **₹152,200.00** | **₹9,597.25** |
