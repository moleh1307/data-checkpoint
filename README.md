# Data Checkpoint

Data Checkpoint is a planned local workflow that checks a CSV and prepares an evidence-backed report for human review.

## Workflow

1. Profile the CSV for row counts, columns, missing values, and candidate keys.
2. Use the profile and the declared schema to route work to a fixed set of specialist checks for required fields, duplicate keys, date formats, and numeric ranges. Each check returns candidate findings with row and column references.
3. Independently recompute each finding from the source rows using deterministic rules. Flag failed verification and skipped rules for human review.
4. Write a short Markdown report with verified findings, affected counts, and any items that need a decision. Read the input CSV without modifying it.

## MVP goal

Run one local command to check a synthetic orders CSV and produce `report.md`. The planned command is `python -m data_checkpoint demo --report report.md`. The demo will use Python's standard library and run offline without credentials.

## Acceptance criteria

- The synthetic demo reports one missing required value, one duplicate order ID group, one invalid date, and one out-of-range amount. Each finding cites its rule and affected rows.
- A clean synthetic input reports zero findings. An unverified candidate appears only as an item for review.
- Repeated runs with the same input produce identical reports and preserve the source CSV.
