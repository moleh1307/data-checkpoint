from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from .checks import Assessment, specialist, verifier
from .inputs import DELIMITERS, profile, read_csv
from .model import (
    MAX_PASSES, MAX_PLANNER_ATTEMPTS, MAX_PLANNER_TIMEOUT_MS, MAX_PREVIEW, MIN_SUPPORT, Bounds,
    CheckpointError, Counts, Dataset, Event, Formula, Locator, Origin, Review, Rule, RuleResult,
    RuleStatus, RunState, Schema, StatisticalLimit, Support,
)
from .planner import Context, Planner, plan
from .schema import load_schema

_ADJUSTMENTS = {"tax", "taxes", "shipping", "freight", "fee", "fees", "adjustment", "surcharge", "tip"}

_QUESTIONS = {
    "ambiguous_balance": "Does the total include tax, shipping, fees, or other adjustments? Declare the intended formula.",
    "competing_proposals": "Which proposed rule should apply to these columns?",
    "insufficient_preview": "Can you provide more examples or declare the intended rule explicitly?",
    "preview_failed": "Can you check the proposal or declare the intended rule in the schema?",
    "no_reference": "Which reference CSV should establish the drift baseline?",
    "no_eligible_records": "Can you supply records with the fields required for this rule?",
    "insufficient_coverage": "Can you supply more records with all rule fields present and valid?",
    "insufficient_reference_coverage": "Can you supply a reference with more usable records?",
    "insufficient_data": "Can you supply enough eligible records for this statistical rule?",
    "zero_spread": "Can you supply a baseline with nonzero variation or declare a fixed range?",
    "budget_exhausted": "Can you increase the full-pass budget or reduce the declared rules?",
    "specialist_failed": "Can you rerun this rule after checking its input and configuration?",
    "verification_failed": "Can you rerun this rule to obtain a complete independent verification?",
    "verification_mismatch": "Can you investigate why the specialist and full-source verification disagree?",
}


@dataclass(frozen=True)
class Options:
    delimiter: str = "auto"
    reference_delimiter: str = "auto"
    preview_rows: int = 5
    passes: int = MAX_PASSES
    planner_attempts: int = 2
    planner_timeout_ms: int = 250

    def __post_init__(self) -> None:
        delimiters = ("auto", *DELIMITERS)
        if self.delimiter not in delimiters or self.reference_delimiter not in delimiters:
            raise ValueError("Unsupported CSV delimiter.")
        for value, minimum, maximum in (
            (self.preview_rows, 1, MAX_PREVIEW),
            (self.passes, 0, MAX_PASSES),
            (self.planner_attempts, 1, MAX_PLANNER_ATTEMPTS),
            (self.planner_timeout_ms, 1, MAX_PLANNER_TIMEOUT_MS),
        ):
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError("Audit option exceeds its supported bounds.")


def _parameters(rule: Rule) -> dict[str, str | int | tuple[str, ...] | None]:
    settings = rule.settings
    if isinstance(settings, Bounds):
        return {
            "min": str(settings.minimum) if settings.minimum is not None else None,
            "max": str(settings.maximum) if settings.maximum is not None else None,
        }
    if isinstance(settings, Formula):
        return {
            "target": rule.columns[0], "factors": settings.factors, "subtract": settings.subtract,
            "add": settings.add, "tolerance": str(settings.tolerance),
        }
    if isinstance(settings, StatisticalLimit):
        return {"threshold": str(settings.threshold), "min_rows": settings.min_rows}
    if rule.op == "type":
        return {"type": settings}
    if rule.op == "compare":
        return {"relation": settings}
    if rule.op == "enum":
        return {"allowed_value_count": len(settings)}
    return {}


@dataclass(frozen=True)
class Scheduled:
    rule: Rule
    origin: Origin
    support: Support | None = None
    assumption: str | None = None

    def result(
        self, status: RuleStatus, reason: str, counts: Counts | None = None,
        evidence: tuple[Locator, ...] = (),
    ) -> RuleResult:
        return RuleResult(
            self.rule.id, self.rule.version, self.rule.op, self.rule.columns, self.origin,
            status, reason, counts, evidence, self.support, self.assumption, _parameters(self.rule),
        )


def _scope(rule: Rule) -> tuple[str, tuple[str, ...]]:
    if rule.op in {"unique", "compare"}:
        return rule.op, tuple(sorted(rule.columns))
    return rule.op, rule.columns[:1]


def _assumption(rule: Rule) -> str:
    if rule.op == "balance":
        formula: Formula = rule.settings
        first, second = formula.factors
        adjustment = "".join(f" − {name}" for name in formula.subtract)
        adjustment += "".join(f" + {name}" for name in formula.add)
        return f"{rule.columns[0]} may equal {first} × {second}{adjustment} within {formula.tolerance}."
    if rule.op == "type":
        return f"Nonmissing values may follow the {rule.settings} type."
    return "The proposed constraint may apply based on the preview."


def _review(
    state: RunState, work: Scheduled, status: RuleStatus, reason: str, *,
    question: str | None = None, counts: Counts | None = None,
) -> None:
    if status != "rejected":
        state.review.append(Review(reason, question or _QUESTIONS[reason], work.rule.id))
    if status == "incomplete" or (work.origin == "declared" and status in {"skipped", "abstained"}):
        state.status = "incomplete"
    state.results.append(work.result(status, reason, counts))


def _available(
    state: RunState, work: Scheduled, data: Dataset, reference: Dataset | None = None
) -> bool:
    rule = work.rule
    missing = [name for name in rule.columns if name not in data.columns]
    if missing:
        _review(
            state, work, "skipped", "missing_columns",
            question=f"Can you supply these columns or revise the rule: {', '.join(missing)}?",
        )
        state.trace.append(Event("route", "skipped", "missing_columns", rule.id))
        return False
    if rule.op == "drift" and reference is None:
        _review(state, work, "skipped", "no_reference")
        state.trace.append(Event("route", "skipped", "no_reference", rule.id))
        return False
    if rule.op == "drift" and rule.columns[0] not in reference.columns:
        _review(
            state, work, "skipped", "missing_reference_column",
            question=f"Can you supply a reference containing {rule.columns[0]}?",
        )
        state.trace.append(Event("route", "skipped", "missing_reference_column", rule.id))
        return False
    return True


def _has_unmodeled_adjustment(rule: Rule, data: Dataset) -> bool:
    return rule.op == "balance" and any(
        _ADJUSTMENTS.intersection(name.split("_"))
        for name in data.columns if name not in rule.columns
    )


def _approve_hypotheses(
    state: RunState, rules: tuple[Rule, ...], preview: Dataset, schema: Schema
) -> list[Scheduled]:
    candidates = []
    declared_scopes = {_scope(rule) for rule in schema.rules}
    declared_ids = {rule.id for rule in schema.rules}
    scopes = Counter(_scope(rule) for rule in rules)
    for rule in rules:
        work = Scheduled(rule, "hypothesis", assumption=_assumption(rule))
        if (
            rule.id in declared_ids or _scope(rule) in declared_scopes
            or (rule.op == "type" and rule.columns[0] in schema.columns)
        ):
            _review(state, work, "rejected", "declared_rule_precedence")
            state.trace.append(Event("plan", "rejected", "declared_rule_precedence", rule.id))
            continue
        if not _available(state, work, preview):
            continue
        try:
            fit = specialist(preview, schema, rule)
        except Exception:
            _review(state, work, "abstained", "preview_failed")
            state.trace.append(Event("plan", "abstained", "preview_failed", rule.id))
            continue
        matching = fit.eligible - fit.violations
        support = Support(len(preview.rows), fit.eligible, matching)
        work = Scheduled(rule, "hypothesis", support, work.assumption)
        reason = None
        if scopes[_scope(rule)] > 1:
            reason = "competing_proposals"
        elif _has_unmodeled_adjustment(rule, preview):
            reason = "ambiguous_balance"
        elif matching < MIN_SUPPORT or matching * 100 < 80 * len(preview.rows):
            reason = "insufficient_preview"
        if reason:
            _review(state, work, "abstained", reason)
            state.trace.append(Event("plan", "abstained", reason, rule.id))
        else:
            candidates.append(work)
            state.trace.append(Event("plan", "accepted_hypothesis", "preview_support", rule.id))
    return candidates


def _coverage(
    verified: Assessment, data: Dataset, schema: Schema, work: Scheduled
) -> str | None:
    if verified.review:
        return verified.review
    if not verified.eligible:
        return "no_eligible_records"
    if work.origin == "hypothesis" or work.rule.op not in {"required", "type"}:
        if verified.eligible * 100 < schema.min_coverage * len(data.rows):
            return "insufficient_coverage"
    return None


def _record_verification(
    verified: Assessment, data: Dataset, schema: Schema, work: Scheduled, state: RunState
) -> None:
    reason = _coverage(verified, data, schema, work)
    if reason:
        _review(
            state, work, "abstained", reason,
            counts=Counts(verified.eligible, reference_eligible_records=verified.reference_eligible),
        )
        state.trace.append(Event("verify", "abstained", reason, work.rule.id))
        return
    counts = Counts(
        verified.eligible, verified.violations, verified.groups, verified.dataset_violations,
        verified.reference_eligible, verified.violations - len(verified.evidence),
    )
    if verified.violations or verified.dataset_violations:
        status = "confirmed" if work.origin == "declared" else "hypothesis_only"
    else:
        status = "clean"
    state.results.append(work.result(status, "full_source_agreement", counts, verified.evidence))


def _execute(
    state: RunState, worklist: list[Scheduled], data: Dataset, schema: Schema,
    reference: Dataset | None, remaining: int,
) -> None:
    for work in worklist:
        rule = work.rule
        if not _available(state, work, data, reference):
            continue
        if not remaining:
            _review(state, work, "incomplete", "budget_exhausted")
            state.trace.append(Event("route", "capped", "budget_exhausted", rule.id, remaining_passes=0))
            continue
        remaining -= 1
        state.trace.append(Event("route", "scheduled", rule.op, rule.id, remaining_passes=remaining))
        try:
            claim = specialist(data, schema, rule, reference)
        except Exception:
            _review(state, work, "incomplete", "specialist_failed")
            state.trace.append(Event("validate", "failed", "specialist_failed", rule.id))
            continue
        state.trace.append(Event("validate", "proposed", "full_source_candidate", rule.id))
        if not remaining:
            _review(state, work, "incomplete", "budget_exhausted")
            state.trace.append(Event("verify", "capped", "budget_exhausted", rule.id, remaining_passes=0))
            continue
        remaining -= 1
        try:
            verified = verifier(data, schema, rule, reference)
        except Exception:
            reason = "verification_failed"
        else:
            reason = None if claim == verified else "verification_mismatch"
        if reason:
            _review(state, work, "incomplete", reason)
            state.trace.append(Event("verify", "failed", reason, rule.id, remaining_passes=remaining))
            continue
        state.trace.append(Event(
            "verify", "matched", "full_source_agreement", rule.id, remaining_passes=remaining
        ))
        _record_verification(verified, data, schema, work, state)


def audit(
    source: Path, schema_path: Path | None, reference_path: Path | None, provider: Planner,
    options: Options = Options(), *, clock: Callable[[], float] = monotonic,
) -> RunState:
    state = RunState(provider.name)
    try:
        schema = load_schema(schema_path)
    except CheckpointError as error:
        state.status = "configuration_error"
        state.review.append(Review(error.code, str(error)))
        state.trace.append(Event("configure", "refused", error.code))
        return state
    try:
        data = read_csv(source, options.delimiter)
        state.trace.append(Event("ingest", "accepted", "input_csv"))
        reference = None
        if reference_path is not None:
            reference = read_csv(reference_path, options.reference_delimiter, "reference CSV")
            state.trace.append(Event("ingest", "accepted", "reference_csv"))
    except CheckpointError as error:
        state.status = "parse_error"
        state.review.append(Review(error.code, str(error)))
        state.trace.append(Event("ingest", "refused", error.code))
        return state

    state.profile = profile(data, schema, options.preview_rows)
    if reference is not None:
        state.reference_profile = profile(reference, schema, 0)
    state.trace.append(Event("profile", "completed", "full_bounded_profile"))
    if not data.rows:
        state.status = "incomplete"
        state.review.append(Review("header_only", "Can you provide data records below the header?"))

    preview = Dataset(data.columns, data.rows[:options.preview_rows], data.delimiter)
    proposed = plan(
        provider, Context(preview, schema), state, options.planner_attempts, options.planner_timeout_ms, clock
    )
    worklist = [Scheduled(rule, "declared") for rule in schema.rules]
    worklist.extend(_approve_hypotheses(state, proposed, preview, schema))
    _execute(state, worklist, data, schema, reference, options.passes)
    state.results.sort(key=lambda result: (result.origin, result.rule_id))
    state.trace.append(Event("report", state.status, "assessment_finished"))
    return state
