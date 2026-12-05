# Data Checkpoint

Data Checkpoint profiles a CSV, selects bounded checks, independently verifies findings, and writes a report for human review. It runs offline on Python 3.10 or later with the standard library.

## Quick start

Run from the repository root.

```sh
python -m data_checkpoint audit examples/v2/orders.csv \
  --schema examples/v2/orders.schema.json --report report.md
```

Use `--format json` for the versioned structured report. Omit `--schema` for generic profiling and optional hypotheses. The default planner runs offline. To inspect a model-generated proposal, use `--planner proposal --proposal examples/v2/orders.proposal.json`. This reads local structured JSON.

## Compare the examples

| Synthetic input | Result |
| --- | --- |
| `orders.csv` with legacy `check` | Zero findings from the original required-field, key, date, and amount checks. |
| `orders.csv` with v2 `audit` | The five preview records support quantity × unit price − discount. Full verification finds the mismatch at record 7, order A007, under that hypothesis. |
| `ambiguous_orders.csv` with the base schema | The planner asks whether tax and shipping belong in the total, even though the preview fits the simpler formula. |
| `ambiguous_orders.csv` with `adjusted_orders.schema.json` | The declared formula includes tax and shipping. Verification confirms one violation at record 7, order B007. |
| `sensors.csv` with `sensors_reference.csv` | The unrelated example verifies a composite duplicate group, enum, range and date violations, an outlier, and dataset drift. |

```sh
python -m data_checkpoint audit examples/v2/ambiguous_orders.csv \
  --schema examples/v2/adjusted_orders.schema.json --format json --report adjusted.json

python -m data_checkpoint audit examples/v2/sensors.csv \
  --schema examples/v2/sensors.schema.json --reference examples/v2/sensors_reference.csv \
  --report sensors.md
```

See the [checked sample reports](examples/v2/reports/) and the [architecture and supported-case matrix](docs/audit-v2.md).

## Report status

`audit` exits with 0 for a complete run, 1 for an incomplete run that needs review, and 2 for input, configuration, or output errors. Confirmed findings and hypothesis-only candidates appear separately. Incomplete runs preserve existing reports. An input error leaves the report path untouched.

## Legacy commands and tests

```sh
python -m data_checkpoint demo --report legacy-demo.md
python -m data_checkpoint check orders.csv --report legacy-check.md
python -B -m unittest -v
```

The original synthetic demo still reports one missing value, one duplicate key group, one invalid date, and one out-of-range amount. The legacy `check` command uses the fixed `order_id`, `order_date`, and `amount` schema and an inclusive amount range of 0 to 10,000.
