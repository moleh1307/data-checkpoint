import operator
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from hashlib import sha256
from itertools import groupby, islice
from statistics import median

from .inputs import is_missing
from .model import (
    MAX_EVIDENCE, Bounds, Column, Dataset, Formula, Locator, Record, Rule, Scalar, Schema,
    StatisticalLimit,
)
from .values import interpret

INELIGIBLE, CLEAN, VIOLATION = 0, 1, 2
_COMPARISONS = {"<": operator.lt, "<=": operator.le, "==": operator.eq,
                ">=": operator.ge, ">": operator.gt}
_EXACT_ARITHMETIC = Context(prec=60)


@dataclass(frozen=True)
class Assessment:
    eligible: int
    violations: int
    groups: int
    dataset_violations: int
    reference_eligible: int | None
    evidence: tuple[Locator, ...]
    fingerprint: str
    review: str | None


@dataclass(frozen=True)
class Observations:
    verdicts: Iterable[int]
    groups: int = 0
    dataset_violations: int = 0
    reference_eligible: int | None = None
    review: str | None = None


class SourceView:
    def __init__(self, data: Dataset, schema: Schema):
        self.rows = data.rows
        self.positions = {column: position for position, column in enumerate(data.columns)}
        self.schema = schema

    def value(self, row: Record, column: str, default: Column) -> Scalar | None:
        raw = row.fields[self.positions[column]]
        if is_missing(raw, self.schema):
            return None
        return interpret(raw, self.schema.columns.get(column, default), self.schema.numbers)

    def key(self, row: Record, columns: tuple[str, ...]) -> tuple[Scalar, ...] | None:
        values = tuple(self.value(row, name, Column()) for name in columns)
        if None in values:
            return None
        return values


def _flag(violation: bool) -> int:
    return VIOLATION if violation else CLEAN


def _row_verdict(rule: Rule, row: Record, source: SourceView) -> int:
    target = rule.columns[0]
    raw = row.fields[source.positions[target]]
    missing = is_missing(raw, source.schema)
    if rule.op == "required":
        return _flag(missing)
    if missing:
        return INELIGIBLE

    if rule.op == "type":
        column = source.schema.columns.get(target, Column(rule.settings))
        return _flag(interpret(raw, column, source.schema.numbers) is None)
    if rule.op == "enum":
        return _flag(raw not in rule.settings)

    target_value = source.value(row, target, Column("decimal"))
    if target_value is None:
        return INELIGIBLE
    if rule.op == "range":
        bounds: Bounds = rule.settings
        return _flag(
            (bounds.minimum is not None and target_value < bounds.minimum)
            or (bounds.maximum is not None and target_value > bounds.maximum)
        )
    if rule.op == "compare":
        other = source.value(row, rule.columns[1], Column("decimal"))
        if other is None:
            return INELIGIBLE
        return _flag(not _COMPARISONS[rule.settings](target_value, other))

    terms: Formula = rule.settings
    values = {
        name: source.value(row, name, Column("decimal"))
        for name in rule.columns[1:]
    }
    if None in values.values():
        return INELIGIBLE
    expected = values[terms.factors[0]] * values[terms.factors[1]]
    expected -= sum((values[name] for name in terms.subtract), Decimal(0))
    expected += sum((values[name] for name in terms.add), Decimal(0))
    return _flag(abs(target_value - expected) > terms.tolerance)


def _specialist_keys(source: SourceView, rule: Rule) -> Observations:
    keys = [source.key(row, rule.columns) for row in source.rows]
    counts = Counter(key for key in keys if key is not None)
    return Observations(
        (INELIGIBLE if key is None else _flag(counts[key] > 1) for key in keys),
        groups=sum(count > 1 for count in counts.values()),
    )


def _verifier_keys(source: SourceView, rule: Rule) -> Observations:
    # Rebuild memberships from the original rows by sorting instead of using the worker's counter.
    keys = []
    verdicts = bytearray(len(source.rows))
    for index, row in enumerate(source.rows):
        key = source.key(row, rule.columns)
        if key is not None:
            keys.append((key, index))
            verdicts[index] = CLEAN
    keys.sort()
    groups = 0
    for _, entries in groupby(keys, key=lambda entry: entry[0]):
        positions = [index for _, index in entries]
        if len(positions) > 1:
            groups += 1
            for index in positions:
                verdicts[index] = VIOLATION
    return Observations(verdicts, groups=groups)


def _statistics(
    source: SourceView, rule: Rule, reference: SourceView | None
) -> Observations:
    column = rule.columns[0]
    limit: StatisticalLimit = rule.settings
    values = [source.value(row, column, Column("decimal")) for row in source.rows]
    eligible = [number for number in values if number is not None]
    flags = [INELIGIBLE if number is None else CLEAN for number in values]
    if rule.op == "drift":
        baseline = [
            reference.value(row, column, Column("decimal")) for row in reference.rows
        ] if reference is not None else []
        baseline = [number for number in baseline if number is not None]
        if len(eligible) < limit.min_rows or len(baseline) < limit.min_rows:
            return Observations(flags, reference_eligible=len(baseline), review="insufficient_data")
        if len(baseline) * 100 < source.schema.min_coverage * len(reference.rows):
            return Observations(
                flags, reference_eligible=len(baseline), review="insufficient_reference_coverage"
            )
        drift = abs(median(eligible) - median(baseline)) > limit.threshold
        return Observations(flags, dataset_violations=int(drift), reference_eligible=len(baseline))

    if len(eligible) < limit.min_rows:
        return Observations(flags, review="insufficient_data")
    center = median(eligible)
    deviation = median(abs(number - center) for number in eligible)
    if not deviation:
        return Observations(flags, review="zero_spread")
    distance = limit.threshold * deviation
    return Observations(
        INELIGIBLE if number is None else _flag(abs(number - center) > distance)
        for number in values
    )


def _observe(
    source: SourceView, rule: Rule, reference: Dataset | None, *, verifying: bool
) -> Observations:
    if rule.op == "unique":
        return _verifier_keys(source, rule) if verifying else _specialist_keys(source, rule)
    if rule.op in {"anomaly", "drift"}:
        baseline = SourceView(reference, source.schema) if reference is not None else None
        return _statistics(source, rule, baseline)
    return Observations(_row_verdict(rule, row, source) for row in source.rows)


def _finish(
    observations: Observations, flags: bytes | bytearray, eligible: int, violations: int,
    evidence: tuple[Locator, ...],
) -> Assessment:
    return Assessment(
        eligible, violations, observations.groups, observations.dataset_violations,
        observations.reference_eligible, evidence, sha256(flags).hexdigest(), observations.review,
    )


def specialist(
    data: Dataset, schema: Schema, rule: Rule, reference: Dataset | None = None
) -> Assessment:
    flags = bytearray()
    evidence = []
    eligible = violations = 0
    with localcontext(_EXACT_ARITHMETIC):
        observations = _observe(SourceView(data, schema), rule, reference, verifying=False)
        for row, verdict in zip(data.rows, observations.verdicts, strict=True):
            flags.append(verdict)
            eligible += verdict != INELIGIBLE
            if verdict == VIOLATION:
                violations += 1
                if len(evidence) < MAX_EVIDENCE:
                    evidence.append(row.locator)
    return _finish(observations, flags, eligible, violations, tuple(evidence))


def verifier(
    data: Dataset, schema: Schema, rule: Rule, reference: Dataset | None = None
) -> Assessment:
    # This pass uses the full immutable source and has no access to preview or candidate evidence.
    with localcontext(_EXACT_ARITHMETIC):
        observations = _observe(SourceView(data, schema), rule, reference, verifying=True)
        flags = bytes(observations.verdicts)
    if len(flags) != len(data.rows):
        raise ValueError("Incomplete verification.")
    evidence = tuple(islice(
        (data.rows[index].locator for index, flag in enumerate(flags) if flag == VIOLATION),
        MAX_EVIDENCE,
    ))
    return _finish(
        observations, flags, len(flags) - flags.count(INELIGIBLE), flags.count(VIOLATION), evidence,
    )
