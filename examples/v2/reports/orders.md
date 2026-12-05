# Data Checkpoint v2 audit

**Status** complete · **Requested planner** offline · **Used planner** offline

Record numbers start at 1 after the header and exclude empty lines. Line spans refer to physical lines in the source CSV.

## Profile

**Records** 8 · **Delimiter** comma · **Preview records** 5

| Column | Blank | Configured sentinel | Distinct present | Candidate key |
| --- | ---: | ---: | ---: | --- |
| amount | 0 | 0 | 8 | Yes |
| discount | 0 | 0 | 5 | — |
| order_date | 0 | 0 | 8 | Yes |
| order_id | 0 | 0 | 8 | Yes |
| quantity | 0 | 0 | 5 | — |
| shop | 0 | 0 | 2 | — |
| total | 0 | 0 | 8 | Yes |
| unit_price | 0 | 0 | 8 | Yes |

## Confirmed findings

None.

## Hypothesis-only candidates

| Rule | Origin | Operation | Columns | Status | Counts | Records and lines |
| --- | --- | --- | --- | --- | --- | --- |
| inferred.total_balance v1 | hypothesis | balance | total, quantity, unit_price, discount | hypothesis_only | 8 eligible · 1 violating | 7 &#40;L8–8&#41; |

- **inferred.total_balance** total may equal quantity × unit_price − discount within 0.01. Preview support 5/5 eligible records from 5 preview records.

## Clean checks

| Rule | Origin | Operation | Columns | Status | Counts | Records and lines |
| --- | --- | --- | --- | --- | --- | --- |
| order_key v1 | declared | unique | shop, order_id | clean | 8 eligible · 0 violating | — |
| positive_quantity v1 | declared | range | quantity | clean | 8 eligible · 0 violating | — |
| schema.required.03 v1 | declared | required | order_date | clean | 8 eligible · 0 violating | — |
| schema.required.04 v1 | declared | required | order_id | clean | 8 eligible · 0 violating | — |
| schema.required.06 v1 | declared | required | shop | clean | 8 eligible · 0 violating | — |
| schema.type.01 v1 | declared | type | amount | clean | 8 eligible · 0 violating | — |
| schema.type.02 v1 | declared | type | discount | clean | 8 eligible · 0 violating | — |
| schema.type.03 v1 | declared | type | order_date | clean | 8 eligible · 0 violating | — |
| schema.type.05 v1 | declared | type | quantity | clean | 8 eligible · 0 violating | — |
| schema.type.07 v1 | declared | type | total | clean | 8 eligible · 0 violating | — |
| schema.type.08 v1 | declared | type | unit_price | clean | 8 eligible · 0 violating | — |

## Rejected, skipped, abstained, or incomplete rules

None.

## Review

None.

## Trace

| Stage | Outcome | Reason | Rule | Attempt | Passes left |
| --- | --- | --- | --- | ---: | ---: |
| ingest | accepted | input_csv | — | — | — |
| profile | completed | full_bounded_profile | — | — | — |
| plan | attempt | offline | — | 1 | — |
| plan | accepted | offline | — | 1 | — |
| plan | accepted_hypothesis | preview_support | inferred.total_balance | — | — |
| route | scheduled | unique | order_key | — | 191 |
| validate | proposed | full_source_candidate | order_key | — | — |
| verify | matched | full_source_agreement | order_key | — | 190 |
| route | scheduled | range | positive_quantity | — | 189 |
| validate | proposed | full_source_candidate | positive_quantity | — | — |
| verify | matched | full_source_agreement | positive_quantity | — | 188 |
| route | scheduled | required | schema.required.03 | — | 187 |
| validate | proposed | full_source_candidate | schema.required.03 | — | — |
| verify | matched | full_source_agreement | schema.required.03 | — | 186 |
| route | scheduled | required | schema.required.04 | — | 185 |
| validate | proposed | full_source_candidate | schema.required.04 | — | — |
| verify | matched | full_source_agreement | schema.required.04 | — | 184 |
| route | scheduled | required | schema.required.06 | — | 183 |
| validate | proposed | full_source_candidate | schema.required.06 | — | — |
| verify | matched | full_source_agreement | schema.required.06 | — | 182 |
| route | scheduled | type | schema.type.01 | — | 181 |
| validate | proposed | full_source_candidate | schema.type.01 | — | — |
| verify | matched | full_source_agreement | schema.type.01 | — | 180 |
| route | scheduled | type | schema.type.02 | — | 179 |
| validate | proposed | full_source_candidate | schema.type.02 | — | — |
| verify | matched | full_source_agreement | schema.type.02 | — | 178 |
| route | scheduled | type | schema.type.03 | — | 177 |
| validate | proposed | full_source_candidate | schema.type.03 | — | — |
| verify | matched | full_source_agreement | schema.type.03 | — | 176 |
| route | scheduled | type | schema.type.05 | — | 175 |
| validate | proposed | full_source_candidate | schema.type.05 | — | — |
| verify | matched | full_source_agreement | schema.type.05 | — | 174 |
| route | scheduled | type | schema.type.07 | — | 173 |
| validate | proposed | full_source_candidate | schema.type.07 | — | — |
| verify | matched | full_source_agreement | schema.type.07 | — | 172 |
| route | scheduled | type | schema.type.08 | — | 171 |
| validate | proposed | full_source_candidate | schema.type.08 | — | — |
| verify | matched | full_source_agreement | schema.type.08 | — | 170 |
| route | scheduled | balance | inferred.total_balance | — | 169 |
| validate | proposed | full_source_candidate | inferred.total_balance | — | — |
| verify | matched | full_source_agreement | inferred.total_balance | — | 168 |
| report | complete | assessment_finished | — | — | — |
