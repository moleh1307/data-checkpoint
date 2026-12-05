# Audit architecture and supported cases

## Execution

1. Load the versioned schema and read the source, plus a reference if specified. The reader checks data and configuration limits before planning.
2. Profile all bounded records. Count blank and configured sentinel values separately, count distinct present values, and mark fully populated unique columns as candidate keys.
3. Select a bounded proposal provider. The offline provider adapts to the available columns and preview values. The optional import provider reads a local JSON document with the same strict proposal schema.
4. Admit a proposal as a hypothesis only when its columns are available and at least four preview records match, covering at least 80% of the preview. Defer competing proposals and balances with unmodeled adjustment columns. Declared rules take precedence.
5. Route declared rules and eligible hypotheses to scalar, composite-key, or statistical specialists. Independently reread the immutable in-memory source for verification. Both passes use the same parsing policy and rule predicates. The verifier reconstructs duplicate groups by sorting, aggregates verdicts separately, and checks agreement on counts, bounded evidence, and a digest of all record verdicts. Neither pass relies on preview outcomes.
6. Publish verified findings and clean checks, and queue abstentions, skipped rules, and incomplete verification for review. The trace records decisions, attempts, fallback, and passes left without timestamps.

The default preview is the first five data records. Adjust it with `--preview-rows` from 1 to 16. A preview can change which hypotheses are proposed. Explicit rules and verified results for a fixed rule use the entire eligible input.

## Schema and rules

A schema has integer `version: 1` and a `columns` object. Each entry has `type` and can have `required`. A currency entry also needs `prefix`. Optional schema fields are `rules`, `numeric`, `null_values`, and `min_coverage`. All declared rule columns must appear in the schema. A declared column missing from the CSV is a review item.

Each rule has `id` and `op` plus the fields below. IDs are lowercase, use letters, digits, dots, underscores, or hyphens, and start with a letter. The `schema.` namespace belongs to generated required and type checks.

| Operation | Rule fields | Semantics |
| --- | --- | --- |
| Required and type | Generated from column declarations | Required checks blanks and configured sentinels. Type checks present values. |
| `unique` | `columns` (1–8) | A composite key uses parsed values for typed columns and trimmed text otherwise. Report the number of duplicate groups and affected records. |
| `enum` | `column`, `values` | Match case-sensitive, trimmed text against a nonempty set. |
| `range` | `column`, `min` and/or `max` | Inclusive numeric or ISO date bounds. |
| `compare` | `left`, `right`, `relation` | Compare two numeric or two date values with `<`, `<=`, `==`, `>=`, or `>`. |
| `balance` | `target`, `factors` (2), optional `subtract`, `add`, `tolerance` | Check the product minus up to four listed terms plus up to four terms, within absolute tolerance. Default tolerance is zero. All fields are distinct and numeric. |
| `anomaly` | `column`, `threshold`, optional `min_rows` | Flag distance from the median greater than the threshold times the median absolute deviation. Abstain for zero spread. |
| `drift` | `column`, `threshold`, optional `min_rows` | Compare current and reference medians using an absolute shift threshold. A finding applies to the dataset and has no row evidence. |

Statistical rules need at least eight eligible records per relevant dataset. `min_rows` can raise that bar. Reference coverage must meet the declared percentage. For declared rules other than required and type checks, and for hypotheses, fewer than `min_coverage` percent eligible records causes abstention. The default is 80. An ineligible row has missing or unparseable fields needed by the rule. Zero eligible records never count as a clean check.

Explicit configuration rejects disjoint ranges, enum sets, and comparisons on the same pair. Integer ranges must admit at least one integer. Each target can have one declared balance formula. The checker has no general constraint solver for contradictions spanning multiple fields and rules.

## Planner boundary

A proposal document has only `version: 1` and `proposals`. It can suggest `type`, `unique`, `enum`, `range`, `compare`, and `balance`. A proposed type uses `column` and `type` and can be text, integer, decimal, or date. Other operations use the rule format above. Proposal documents cannot select input or report paths, supply evidence, approve rules, call tools, or execute code. The import provider reads the file without launching a model. File contents stay local.

The offline provider suggests decimal or date types for undeclared columns with adequate preview support. Its balance template recognizes quantity, unit price, discount, and total, with a tolerance of 0.01. Apparent tax, shipping, fee, freight, adjustment, surcharge, or tip columns cause it to ask for the intended formula when they are unmodeled. Other business meanings require an explicit schema. Hypothesis results remain separate until the relevant rule or type is declared in that schema.

The trace distinguishes the requested and used providers. The provider gets two attempts by default. Timeouts and transient unavailability can be retried. Invalid proposals fall back immediately to the offline provider. The default deadline is 250 ms per attempt, with cooperative checks and rejection of late results. There is no preemptive cancellation of blocked I/O. Runtime providers are bounded built-ins and there is no plugin or subprocess interface. Full specialist and verifier passes share a separate work budget.

## Supported input and limits

| Case | Behavior |
| --- | --- |
| CSV format | UTF-8 with optional BOM. LF and CRLF, quoted delimiters, double-quoted values, and multiline fields are supported. Empty physical lines outside fields are ignored. |
| Delimiters | Comma, semicolon, tab, or pipe. Auto mode requires exactly one candidate from the header. Set the delimiter explicitly for a single column or an ambiguous header. |
| Headers | Each must be nonempty and at most 80 characters, with no control characters. Apply NFKC, outer trimming, case folding, and convert whitespace or hyphen runs to underscores. Collisions and duplicates fail closed. |
| Row shape | Short, long, or otherwise ragged rows, invalid UTF-8 and malformed quoted input fail the run. An empty source is an error. A header-only source yields an incomplete report. |
| Missingness | Trim surrounding whitespace from cells. Empty cells and explicitly configured, case-sensitive `null_values` are missing. Text such as `NULL` stays text unless configured. Zero stays present unless explicitly configured as a sentinel. |
| Numeric locale | Plain ASCII signed decimals. The default decimal mark is a dot with no grouping. A schema can declare a dot or comma decimal mark and an optional distinct dot, comma, or space grouping mark. Grouped digits after the first group must come in threes. There is no locale guessing, scientific notation, NaN, infinity, or automatic rounding. |
| Precision and time | Up to 18 integral and 6 fractional digits. Integers have no fractional part. Currency values use the exact configured prefix (three uppercase letters or $, €, £, ₺), then an optional space and signed amount. Dates are ISO calendar dates only. No currency conversion or timestamps. |
| Input caps | Per CSV, 2 MiB, 12,000 records, 64 columns, 200,000 cells, and 4,096 characters per field. Schema and proposal files are limited to 64 KiB each. Larger inputs require a separate streaming implementation. |
| Work and evidence | Up to 80 declared rules, 16 proposals, and 192 full passes per run. Each specialist or verifier pass costs one. Report up to eight record locators per rule and the exact total and omitted count. |

Both report formats use the same versioned state, including rule origin, applicability, parameters, counts, and stable record and physical line locators. They omit raw sample cells, input paths, and configured enum values. Normalized header names and non-enum rule parameters remain visible.

## Exit and output behavior

| Code | Result |
| --- | --- |
| `0` | The run completed. The report can contain confirmed findings, clean checks, hypothesis-only candidates, or optional proposals that require a decision. |
| `1` | The run is incomplete due to unavailable declared fields, insufficient coverage or data, exhausted work, or failed verification. Write the incomplete report only to a new path. Preserve earlier reports and ask for another path if needed. |
| `2` | Input, schema, argument, or output error. Refuse the run and preserve previous reports. V2 JSON mode writes structured ingest or configuration diagnostics to stderr once the arguments have parsed. |

Output is atomic and never replaces a source, reference, schema, or proposal file. An incomplete report uses atomic creation on a filesystem that supports hard links. Verification failures carry no confirmed counts or row evidence for the affected rule. Other verified rules can still appear in the same incomplete report.

The original `demo` and `check` commands retain their fixed orders checks and original exit behavior. Use `audit` for the versioned workflow.
