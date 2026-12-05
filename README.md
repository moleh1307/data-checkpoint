# Data Checkpoint

Data Checkpoint checks an orders CSV and prepares an evidence-backed Markdown report for human review. It runs offline with Python 3.10 or later and uses only the standard library.

## Run the demo

Run the demo from the repository root.

```sh
python -m data_checkpoint demo --report report.md
```

The command reads the bundled synthetic `demo_orders.csv` and writes `report.md`. It reports one missing required value, one duplicate order ID group, one invalid date, and one out-of-range amount. Record numbers start at 1 after the header and exclude empty lines.

## Workflow

1. Profile the CSV for row counts, columns, missing values, and candidate keys.
2. Use the profile and the declared schema to route work to a fixed set of specialist checks for required fields, duplicate keys, date formats, and numeric ranges. Each check returns candidate findings with row and column references.
3. Independently recompute each finding from the source rows using deterministic rules. Flag failed verification and skipped rules for human review.
4. Write a short Markdown report with verified findings, affected counts, and any items that need a decision. Read the input CSV without modifying it.

## Check an orders CSV

```sh
python -m data_checkpoint check orders.csv --report report.md
```

Use a comma-separated UTF-8 CSV with a header. The fixed schema requires a nonempty, unique `order_id`, a calendar date in `YYYY-MM-DD` format for `order_date`, and a plain decimal `amount` from 0 to 10,000 inclusive. Checks trim surrounding whitespace. Additional columns are profiled.

The report separates verified findings from items that need human review. Missing columns cause the corresponding checks to be listed for review. A malformed CSV produces an error and preserves any existing report. Successful runs replace the selected report file and preserve the source CSV.

## Tests

```sh
python -m unittest -v
```

The tests cover the four expected demo findings and their records, byte-identical reports across repeated runs, a clean CSV with zero findings, and the handling of unverified candidates and missing columns.
