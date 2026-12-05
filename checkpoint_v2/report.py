import json
from html import escape

from .model import Profile, RuleResult, RunState

_MARKUP = {ord(char): f"&#{ord(char)};" for char in "\\*[]!~{}()|:" + chr(96)}


def _cell(value: object) -> str:
    if value is None:
        return "—"
    return escape(" ".join(str(value).splitlines()), quote=False).translate(_MARKUP)


def _profile(title: str, profile: Profile) -> list[str]:
    lines = [
        f"## {title}", "",
        f"**Records** {profile.records} · **Delimiter** {profile.delimiter} · "
        f"**Preview records** {profile.preview_records}",
        "",
        "| Column | Blank | Configured sentinel | Distinct present | Candidate key |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for item in profile.columns:
        lines.append(
            f"| {_cell(item.column)} | {item.blank} | {item.sentinel} | "
            f"{item.distinct_nonmissing} | {'Yes' if item.candidate_key else '—'} |"
        )
    return lines


def _rule_row(result: RuleResult) -> str:
    counts = result.counts
    evidence = ", ".join(
        f"{row.record} (L{row.line_start}–{row.line_end})"
        for row in result.evidence
    )
    if counts and counts.omitted_evidence:
        evidence += f" +{counts.omitted_evidence} omitted"
    totals = []
    if counts:
        totals.append(f"{counts.eligible_records} eligible")
        if counts.violating_records is not None:
            totals.append(f"{counts.violating_records} violating")
        if counts.duplicate_groups:
            totals.append(f"{counts.duplicate_groups} duplicate group(s)")
        if counts.reference_eligible_records is not None:
            totals.append(f"{counts.reference_eligible_records} reference eligible")
            totals.append(f"{counts.dataset_violations} dataset flag(s)")
    values = [
        f"{result.rule_id} v{result.version}", result.origin, result.operation, ", ".join(result.columns),
        result.status, " · ".join(totals) or None, evidence or None,
    ]
    return "| " + " | ".join(_cell(value) for value in values) + " |"


def _check_section(title: str, results: list[RuleResult]) -> list[str]:
    if not results:
        return [f"## {title}", "", "None."]
    lines = [
        f"## {title}", "",
        "| Rule | Origin | Operation | Columns | Status | Counts | Records and lines |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *(_rule_row(result) for result in results),
    ]
    if any(result.assumption is not None for result in results):
        lines.append("")
        for result in results:
            if result.assumption is None:
                continue
            support = result.support
            preview = (
                f" Preview support {support.matching_records}/{support.eligible_records} eligible records "
                f"from {support.preview_records} preview records."
                if support is not None else ""
            )
            lines.append(f"- **{_cell(result.rule_id)}** {_cell(result.assumption)}{preview}")
    return lines


def markdown(state: RunState) -> str:
    lines = [
        "# Data Checkpoint v2 audit", "",
        f"**Status** {_cell(state.status)} · **Requested planner** {_cell(state.requested_planner)}"
        f" · **Used planner** {_cell(state.used_planner)}", "",
        "Record numbers start at 1 after the header and exclude empty lines. "
        "Line spans refer to physical lines in the source CSV.",
    ]
    profiles = (("Profile", state.profile), ("Reference profile", state.reference_profile))
    for title, snapshot in profiles:
        if snapshot is not None:
            lines.extend(["", *_profile(title, snapshot)])
    for title, statuses in (
        ("Confirmed findings", {"confirmed"}),
        ("Hypothesis-only candidates", {"hypothesis_only"}),
        ("Clean checks", {"clean"}),
        ("Rejected, skipped, abstained, or incomplete rules", {"rejected", "skipped", "abstained", "incomplete"}),
    ):
        lines.extend(["", *_check_section(title, [
            result for result in state.results if result.status in statuses
        ])])

    lines.extend(["", "## Review", ""])
    for item in state.review:
        rule = f" **{_cell(item.rule_id)}**" if item.rule_id else ""
        lines.append(f"- **{_cell(item.code)}**{rule} {_cell(item.question)}")
    if not state.review:
        lines.append("None.")

    lines.extend([
        "", "## Trace", "",
        "| Stage | Outcome | Reason | Rule | Attempt | Passes left |",
        "| --- | --- | --- | --- | ---: | ---: |",
    ])
    for event in state.trace:
        values = (event.stage, event.outcome, event.reason, event.rule_id, event.attempt, event.remaining_passes)
        lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    return "\n".join(lines) + "\n"


def json_report(state: RunState) -> str:
    return json.dumps(state.as_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
