# Data Checkpoint v2 audit

**Status** complete · **Requested planner** offline · **Used planner** offline

Record numbers start at 1 after the header and exclude empty lines. Line spans refer to physical lines in the source CSV.

## Profile

**Records** 8 · **Delimiter** comma · **Preview records** 5

| Column | Blank | Configured sentinel | Distinct present | Candidate key |
| --- | ---: | ---: | ---: | --- |
| inspected | 0 | 0 | 3 | — |
| installed | 0 | 0 | 8 | Yes |
| reading | 0 | 0 | 5 | — |
| sensor_id | 0 | 0 | 4 | — |
| site | 0 | 0 | 2 | — |
| status | 0 | 0 | 3 | — |

## Reference profile

**Records** 8 · **Delimiter** comma · **Preview records** 0

| Column | Blank | Configured sentinel | Distinct present | Candidate key |
| --- | ---: | ---: | ---: | --- |
| reading | 0 | 0 | 4 | — |
| sensor_id | 0 | 0 | 4 | — |
| site | 0 | 0 | 2 | — |

## Confirmed findings

| Rule | Origin | Operation | Columns | Status | Counts | Records and lines |
| --- | --- | --- | --- | --- | --- | --- |
| allowed_status v1 | declared | enum | status | confirmed | 8 eligible · 1 violating | 5 &#40;L6–6&#41; |
| installation_order v1 | declared | compare | installed, inspected | confirmed | 8 eligible · 1 violating | 8 &#40;L9–9&#41; |
| reading_drift v1 | declared | drift | reading | confirmed | 8 eligible · 0 violating · 8 reference eligible · 1 dataset flag&#40;s&#41; | — |
| reading_outlier v1 | declared | anomaly | reading | confirmed | 8 eligible · 1 violating | 4 &#40;L5–5&#41; |
| reading_range v1 | declared | range | reading | confirmed | 8 eligible · 1 violating | 4 &#40;L5–5&#41; |
| sensor_key v1 | declared | unique | site, sensor_id | confirmed | 8 eligible · 2 violating · 1 duplicate group&#40;s&#41; | 3 &#40;L4–4&#41;, 4 &#40;L5–5&#41; |

## Hypothesis-only candidates

None.

## Clean checks

| Rule | Origin | Operation | Columns | Status | Counts | Records and lines |
| --- | --- | --- | --- | --- | --- | --- |
| schema.required.03 v1 | declared | required | reading | clean | 8 eligible · 0 violating | — |
| schema.required.04 v1 | declared | required | sensor_id | clean | 8 eligible · 0 violating | — |
| schema.required.05 v1 | declared | required | site | clean | 8 eligible · 0 violating | — |
| schema.required.06 v1 | declared | required | status | clean | 8 eligible · 0 violating | — |
| schema.type.01 v1 | declared | type | inspected | clean | 8 eligible · 0 violating | — |
| schema.type.02 v1 | declared | type | installed | clean | 8 eligible · 0 violating | — |
| schema.type.03 v1 | declared | type | reading | clean | 8 eligible · 0 violating | — |

## Rejected, skipped, abstained, or incomplete rules

None.

## Review

None.

## Trace

| Stage | Outcome | Reason | Rule | Attempt | Passes left |
| --- | --- | --- | --- | ---: | ---: |
| ingest | accepted | input_csv | — | — | — |
| ingest | accepted | reference_csv | — | — | — |
| profile | completed | full_bounded_profile | — | — | — |
| plan | attempt | offline | — | 1 | — |
| plan | accepted | offline | — | 1 | — |
| route | scheduled | enum | allowed_status | — | 191 |
| validate | proposed | full_source_candidate | allowed_status | — | — |
| verify | matched | full_source_agreement | allowed_status | — | 190 |
| route | scheduled | compare | installation_order | — | 189 |
| validate | proposed | full_source_candidate | installation_order | — | — |
| verify | matched | full_source_agreement | installation_order | — | 188 |
| route | scheduled | drift | reading_drift | — | 187 |
| validate | proposed | full_source_candidate | reading_drift | — | — |
| verify | matched | full_source_agreement | reading_drift | — | 186 |
| route | scheduled | anomaly | reading_outlier | — | 185 |
| validate | proposed | full_source_candidate | reading_outlier | — | — |
| verify | matched | full_source_agreement | reading_outlier | — | 184 |
| route | scheduled | range | reading_range | — | 183 |
| validate | proposed | full_source_candidate | reading_range | — | — |
| verify | matched | full_source_agreement | reading_range | — | 182 |
| route | scheduled | required | schema.required.03 | — | 181 |
| validate | proposed | full_source_candidate | schema.required.03 | — | — |
| verify | matched | full_source_agreement | schema.required.03 | — | 180 |
| route | scheduled | required | schema.required.04 | — | 179 |
| validate | proposed | full_source_candidate | schema.required.04 | — | — |
| verify | matched | full_source_agreement | schema.required.04 | — | 178 |
| route | scheduled | required | schema.required.05 | — | 177 |
| validate | proposed | full_source_candidate | schema.required.05 | — | — |
| verify | matched | full_source_agreement | schema.required.05 | — | 176 |
| route | scheduled | required | schema.required.06 | — | 175 |
| validate | proposed | full_source_candidate | schema.required.06 | — | — |
| verify | matched | full_source_agreement | schema.required.06 | — | 174 |
| route | scheduled | type | schema.type.01 | — | 173 |
| validate | proposed | full_source_candidate | schema.type.01 | — | — |
| verify | matched | full_source_agreement | schema.type.01 | — | 172 |
| route | scheduled | type | schema.type.02 | — | 171 |
| validate | proposed | full_source_candidate | schema.type.02 | — | — |
| verify | matched | full_source_agreement | schema.type.02 | — | 170 |
| route | scheduled | type | schema.type.03 | — | 169 |
| validate | proposed | full_source_candidate | schema.type.03 | — | — |
| verify | matched | full_source_agreement | schema.type.03 | — | 168 |
| route | scheduled | unique | sensor_key | — | 167 |
| validate | proposed | full_source_candidate | sensor_key | — | — |
| verify | matched | full_source_agreement | sensor_key | — | 166 |
| report | complete | assessment_finished | — | — | — |
