# Milestone 01 · CSV audit

**Status: Complete**

## Goal

Read a transaction CSV, check its rows, and show the user a clear summary.

## What FinSight does

- Includes a sample statement and a CSV template.
- Checks dates, amounts, and debit or credit direction.
- Calculates spending and credit totals.
- Groups spending by month and category.
- Flags possible duplicate charges.
- Links refunds to earlier purchases when the statement has enough information.
- Lets the user audit the sample or choose another CSV.

## Checked result

The 22-row sample reports **₹9,597.25 gross spending** and **one possible duplicate group**. A basic CSV with `date`, `description`, `amount`, and `type` can also be audited.

See the [CSV guide](../Dataset/README.md) for supported columns and formats.
