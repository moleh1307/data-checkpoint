import re
from collections import defaultdict
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path

from .inputs import normalize_column, read_json, valid_column_name
from .model import (
    MAX_COLUMNS,
    MAX_DECLARED_RULES,
    MAX_PROPOSALS,
    MAX_ROWS,
    MIN_STATS,
    Bounds,
    CheckpointError,
    Column,
    Formula,
    NumberPolicy,
    Rule,
    Schema,
    StatisticalLimit,
)
from .values import NUMERIC, parse_date, parse_number

KINDS = {"text", "integer", "decimal", "currency", "date"}
_OPERATIONS = {"unique", "enum", "range", "compare", "balance", "anomaly", "drift"}
_PROPOSABLE = {"type", "unique", "enum", "range", "compare", "balance"}
_RULE_ID = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
_CURRENCY = re.compile(r"(?:[A-Z]{3}|[$€£₺])")
_COMPARE_SIGNS = {"<": {-1}, "<=": {-1, 0}, "==": {0}, ">=": {0, 1}, ">": {1}}


def _fail(message: str) -> None:
    raise CheckpointError("invalid_rule_format", message)


def _fields(value: object, required: set[str], optional: set[str], role: str) -> dict:
    if not isinstance(value, dict) or not required <= value.keys() <= required | optional:
        _fail(f"{role} has missing or unsupported fields.")
    return value


def _sequence(value: object, lower: int, upper: int, role: str) -> list:
    if not isinstance(value, list) or not lower <= len(value) <= upper:
        _fail(f"{role} must be a list of {lower} to {upper} items.")
    return value


def _integer(value: object, lower: int, upper: int, role: str) -> int:
    if type(value) is not int or not lower <= value <= upper:
        _fail(f"{role} must be an integer from {lower} to {upper}.")
    return value


def _column_name(value: object) -> str:
    if not isinstance(value, str) or not valid_column_name(value):
        _fail("A column reference is blank or invalid.")
    return normalize_column(value)


def _column_list(value: object, lower: int, upper: int) -> tuple[str, ...]:
    result = tuple(_column_name(item) for item in _sequence(value, lower, upper, "Columns"))
    if len(set(result)) != len(result):
        _fail("A rule contains repeated column references.")
    return result


def _decimal(value: object) -> Decimal:
    number = parse_number(value, NumberPolicy()) if isinstance(value, str) else None
    if number is None:
        _fail("Rule numeric literals must be bounded dot-decimal strings.")
    return number


def _values(value: object, lower: int) -> tuple[str, ...]:
    items = _sequence(value, lower, 64, "Values")
    if any(not isinstance(item, str) or not item or item.strip() != item or len(item) > 128 for item in items):
        _fail("Values must be nonempty trimmed strings of at most 128 characters.")
    if len(set(items)) != len(items):
        _fail("Values contain duplicates.")
    return tuple(sorted(items))


_RULE_FIELDS = {
    "type": ({"column", "type"}, set()),
    "unique": ({"columns"}, set()),
    "enum": ({"column", "values"}, set()),
    "range": ({"column"}, {"min", "max"}),
    "compare": ({"left", "right", "relation"}, set()),
    "balance": ({"target", "factors"}, {"subtract", "add", "tolerance"}),
    "anomaly": ({"column", "threshold"}, {"min_rows"}),
    "drift": ({"column", "threshold"}, {"min_rows"}),
}


def parse_rule(raw: object, schema: Schema, *, hypothesis: bool = False) -> Rule:
    base = _fields(raw, {"id", "op"}, set().union(*(req | opt for req, opt in _RULE_FIELDS.values())), "Rule")
    rule_id, op = base["id"], base["op"]
    if not isinstance(rule_id, str) or not _RULE_ID.fullmatch(rule_id) or rule_id.startswith("schema."):
        _fail("Rule IDs must be lowercase identifiers outside the reserved schema namespace.")
    if not isinstance(op, str) or op not in (_PROPOSABLE if hypothesis else _OPERATIONS):
        _fail("Rule uses an operation outside the allowlist.")
    required, optional = _RULE_FIELDS[op]
    _fields(base, required | {"id", "op"}, optional, "Rule")

    settings = None
    if op == "unique":
        columns = _column_list(base["columns"], 1, 8)
    elif op == "compare":
        columns = _column_list([base["left"], base["right"]], 2, 2)
        relation = base["relation"]
        if not isinstance(relation, str) or relation not in _COMPARE_SIGNS:
            _fail("Comparison relation must be <, <=, ==, >=, or >.")
        settings = relation
    elif op == "balance":
        factors = _column_list(base["factors"], 2, 2)
        subtract = _column_list(base.get("subtract", []), 0, 4)
        add = _column_list(base.get("add", []), 0, 4)
        columns = (_column_name(base["target"]), *factors, *subtract, *add)
        if len(set(columns)) != len(columns):
            _fail("A balance formula must use distinct columns.")
        tolerance = _decimal(base.get("tolerance", "0"))
        if tolerance < 0:
            _fail("Balance tolerance must be nonnegative.")
        settings = Formula((factors[0], factors[1]), subtract, add, tolerance)
    else:
        columns = (_column_name(base["column"]),)

    if not hypothesis and any(column not in schema.columns for column in columns):
        _fail("Every declared rule column must appear in the schema columns.")
    kinds = [schema.columns.get(column, Column("decimal")).kind for column in columns]
    kind = kinds[0]
    if op == "type":
        settings = base["type"]
        if not isinstance(settings, str) or settings not in KINDS - {"currency"}:
            _fail("A proposed type must be text, integer, decimal, or date.")
    elif op == "enum":
        if columns[0] in schema.columns and kind != "text":
            _fail("Enum rules require a text column.")
        settings = _values(base["values"], 1)
        if schema.null_values.intersection(settings):
            _fail("Enum values conflict with declared null sentinels.")
    elif op == "range":
        if kind not in NUMERIC | {"date"} or not ({"min", "max"} & base.keys()):
            _fail("Range rules require a numeric or date column and at least one bound.")
        bounds = []
        for side in ("min", "max"):
            if side not in base:
                bounds.append(None)
            elif kind == "date":
                parsed = parse_date(base[side]) if isinstance(base[side], str) else None
                if parsed is None:
                    _fail("Date bounds must be valid ISO calendar dates.")
                bounds.append(parsed)
            else:
                bounds.append(_decimal(base[side]))
        settings = Bounds(*bounds)
        _assert_interval(settings.minimum, settings.maximum, kind)
    elif op == "compare":
        if not (all(kind in NUMERIC for kind in kinds) or kinds == ["date", "date"]):
            _fail("Comparisons require compatible numeric or ISO date columns.")
    elif op in {"balance", "anomaly", "drift"}:
        if any(kind not in NUMERIC for kind in kinds):
            _fail("This operation requires numeric columns.")
        if op != "balance":
            minimum = _integer(base.get("min_rows", MIN_STATS), MIN_STATS, MAX_ROWS, "min_rows")
            threshold = _decimal(base["threshold"])
            if threshold <= 0:
                _fail("A statistical threshold must be positive.")
            settings = StatisticalLimit(threshold, minimum)
    return Rule(rule_id, op, columns, settings)


def _assert_interval(lower, upper, kind: str) -> None:
    if lower is None or upper is None:
        return
    if kind == "integer":
        lower = lower.to_integral_value(rounding=ROUND_CEILING)
        upper = upper.to_integral_value(rounding=ROUND_FLOOR)
    if lower > upper:
        raise CheckpointError("contradictory_rules", "Range rules have no common permitted value.")


def _check_consistency(rules: tuple[Rule, ...], schema: Schema) -> None:
    ranges = defaultdict(list)
    enums = defaultdict(list)
    comparisons = defaultdict(list)
    balances = set()
    for rule in rules:
        if rule.op == "range":
            ranges[rule.columns[0]].append(rule.settings)
        elif rule.op == "enum":
            enums[rule.columns[0]].append(set(rule.settings))
        elif rule.op == "compare":
            pair = tuple(sorted(rule.columns))
            signs = _COMPARE_SIGNS[rule.settings]
            comparisons[pair].append(signs if rule.columns == pair else {-sign for sign in signs})
        elif rule.op == "balance":
            if rule.columns[0] in balances:
                raise CheckpointError(
                    "contradictory_rules", "Declare a single balance formula per target column."
                )
            balances.add(rule.columns[0])
    for column, intervals in ranges.items():
        lower = max((item.minimum for item in intervals if item.minimum is not None), default=None)
        upper = min((item.maximum for item in intervals if item.maximum is not None), default=None)
        _assert_interval(lower, upper, schema.columns[column].kind)
    for variants in (*enums.values(), *comparisons.values()):
        if not set.intersection(*variants):
            raise CheckpointError("contradictory_rules", "Declared rules have disjoint allowed values.")


def load_schema(path: Path | None) -> Schema:
    if path is None:
        return Schema()
    raw = _fields(
        read_json(path, "schema"), {"version", "columns"},
        {"numeric", "null_values", "min_coverage", "rules"}, "Schema"
    )
    _integer(raw["version"], 1, 1, "Schema version")
    numeric = _fields(raw.get("numeric", {}), set(), {"decimal_mark", "grouping_mark"}, "Numeric policy")
    decimal, grouping = numeric.get("decimal_mark", "."), numeric.get("grouping_mark")
    if decimal not in (".", ",") or grouping not in (None, ".", ",", " ") or grouping == decimal:
        _fail("Numeric policy must use different supported decimal and grouping marks.")

    if not isinstance(raw["columns"], dict) or len(raw["columns"]) > MAX_COLUMNS:
        _fail("Schema columns must be a bounded object.")
    columns = {}
    for name, spec in raw["columns"].items():
        name = _column_name(name)
        if name in columns:
            _fail("Schema columns collide after normalization.")
        spec = _fields(spec, {"type"}, {"required", "prefix"}, "Column")
        kind, required, prefix = spec["type"], spec.get("required", False), spec.get("prefix")
        if not isinstance(kind, str) or kind not in KINDS or type(required) is not bool:
            _fail("Column type or required flag is invalid.")
        if kind == "currency":
            if not isinstance(prefix, str) or not _CURRENCY.fullmatch(prefix):
                _fail("Currency columns require an explicit supported prefix.")
        elif "prefix" in spec:
            _fail("Only currency columns may declare a prefix.")
        columns[name] = Column(kind, required, prefix)

    schema = Schema(
        columns=columns, numbers=NumberPolicy(decimal, grouping),
        null_values=frozenset(_values(raw.get("null_values", []), 0)),
        min_coverage=_integer(raw.get("min_coverage", 80), 1, 100, "min_coverage"),
    )
    rules = [
        parse_rule(rule, schema)
        for rule in _sequence(raw.get("rules", []), 0, MAX_DECLARED_RULES, "Rules")
    ]
    for index, (name, spec) in enumerate(sorted(columns.items()), start=1):
        if spec.required:
            rules.append(Rule(f"schema.required.{index:02d}", "required", (name,)))
        if spec.kind != "text":
            rules.append(Rule(f"schema.type.{index:02d}", "type", (name,), spec.kind))
    if len(rules) > MAX_DECLARED_RULES:
        _fail("Combined explicit and generated rule count exceeds the declared rule limit.")
    if len({rule.id for rule in rules}) != len(rules):
        _fail("Declared rule IDs must be unique.")
    result = tuple(sorted(rules, key=lambda rule: rule.id))
    _check_consistency(result, schema)
    return Schema(columns, result, schema.numbers, schema.null_values, schema.min_coverage)


def parse_proposals(payload: object, schema: Schema) -> tuple[Rule, ...]:
    raw = _fields(payload, {"version", "proposals"}, set(), "Proposal document")
    _integer(raw["version"], 1, 1, "Proposal version")
    proposed = tuple(
        parse_rule(item, schema, hypothesis=True)
        for item in _sequence(raw["proposals"], 0, MAX_PROPOSALS, "Proposals")
    )
    if len({rule.id for rule in proposed}) != len(proposed):
        _fail("Proposal IDs must be unique.")
    return tuple(sorted(proposed, key=lambda rule: rule.id))
