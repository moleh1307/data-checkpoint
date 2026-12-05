from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

MAX_BYTES = 2 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
MAX_ROWS = 12_000
MAX_COLUMNS = 64
MAX_CELLS = 200_000
MAX_FIELD = 4_096
MAX_DECLARED_RULES = 80
MAX_PROPOSALS = 16
MAX_PASSES = 2 * (MAX_DECLARED_RULES + MAX_PROPOSALS)
MAX_PREVIEW = 16
MAX_EVIDENCE = 8
MAX_PLANNER_ATTEMPTS = 3
MAX_PLANNER_TIMEOUT_MS = 5_000
MIN_SUPPORT = 4
MIN_STATS = 8

Kind = Literal["text", "integer", "decimal", "currency", "date"]
Operation = Literal[
    "required", "type", "unique", "enum", "range", "compare", "balance", "anomaly", "drift"
]
Origin = Literal["declared", "hypothesis"]
RuleStatus = Literal[
    "confirmed", "clean", "hypothesis_only", "rejected", "skipped", "abstained", "incomplete"
]
RunStatus = Literal["complete", "incomplete", "parse_error", "configuration_error"]
Scalar = str | Decimal | date


class CheckpointError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Locator:
    record: int
    line_start: int
    line_end: int


@dataclass(frozen=True)
class Record:
    locator: Locator
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Dataset:
    columns: tuple[str, ...]
    rows: tuple[Record, ...]
    delimiter: str


@dataclass(frozen=True)
class NumberPolicy:
    decimal_mark: str = "."
    grouping_mark: str | None = None


@dataclass(frozen=True)
class Column:
    kind: Kind = "text"
    required: bool = False
    prefix: str | None = None


@dataclass(frozen=True)
class Bounds:
    minimum: Decimal | date | None
    maximum: Decimal | date | None


@dataclass(frozen=True)
class Formula:
    factors: tuple[str, str]
    subtract: tuple[str, ...]
    add: tuple[str, ...]
    tolerance: Decimal


@dataclass(frozen=True)
class StatisticalLimit:
    threshold: Decimal
    min_rows: int


@dataclass(frozen=True)
class Rule:
    id: str
    op: Operation
    columns: tuple[str, ...]
    settings: Bounds | Formula | StatisticalLimit | str | tuple[str, ...] | None = None
    version: int = 1


@dataclass(frozen=True)
class Schema:
    columns: dict[str, Column] = field(default_factory=dict)
    rules: tuple[Rule, ...] = ()
    numbers: NumberPolicy = field(default_factory=NumberPolicy)
    null_values: frozenset[str] = frozenset()
    min_coverage: int = 80


@dataclass(frozen=True)
class ColumnProfile:
    column: str
    blank: int
    sentinel: int
    distinct_nonmissing: int
    candidate_key: bool


@dataclass(frozen=True)
class Profile:
    records: int
    columns: tuple[ColumnProfile, ...]
    preview_records: int
    delimiter: str


@dataclass(frozen=True)
class Support:
    preview_records: int
    eligible_records: int
    matching_records: int


@dataclass(frozen=True)
class Counts:
    eligible_records: int
    violating_records: int | None = None
    duplicate_groups: int = 0
    dataset_violations: int = 0
    reference_eligible_records: int | None = None
    omitted_evidence: int = 0


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    version: int
    operation: Operation
    columns: tuple[str, ...]
    origin: Origin
    status: RuleStatus
    reason: str
    counts: Counts | None = None
    evidence: tuple[Locator, ...] = ()
    support: Support | None = None
    assumption: str | None = None
    parameters: dict[str, str | int | tuple[str, ...] | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Review:
    code: str
    question: str
    rule_id: str | None = None


@dataclass(frozen=True)
class Event:
    stage: str
    outcome: str
    reason: str
    rule_id: str | None = None
    attempt: int | None = None
    remaining_passes: int | None = None


@dataclass
class RunState:
    requested_planner: str
    version: int = 2
    status: RunStatus = "complete"
    used_planner: str | None = None
    profile: Profile | None = None
    reference_profile: Profile | None = None
    results: list[RuleResult] = field(default_factory=list)
    review: list[Review] = field(default_factory=list)
    trace: list[Event] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)
