"""Profile an orders CSV and verify quality findings before reporting them."""

import argparse
import csv
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TextIO


@dataclass(frozen=True)
class CsvData:
    columns: dict[str, tuple[str, ...]]
    record_count: int


@dataclass(frozen=True)
class ColumnProfile:
    missing: int
    distinct: int


@dataclass(frozen=True)
class Rule:
    name: str
    column: str


@dataclass(frozen=True)
class Finding:
    rule: Rule
    records: tuple[int, ...]


DUPLICATE_KEY = Rule("duplicate-key", "order_id")
RULES = (
    Rule("required", "order_id"),
    Rule("required", "order_date"),
    Rule("required", "amount"),
    DUPLICATE_KEY,
    Rule("date-format", "order_date"),
    Rule("numeric-range", "amount"),
)
DATE_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
AMOUNT_FORMAT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")
MAX_AMOUNT = Decimal("10000")


def invalid_date(value: str) -> bool:
    if not value:
        return False
    if not DATE_FORMAT.fullmatch(value):
        return True
    try:
        date.fromisoformat(value)
    except ValueError:
        return True
    return False


def invalid_amount(value: str) -> bool:
    if not value:
        return False
    return not AMOUNT_FORMAT.fullmatch(value) or not 0 <= Decimal(value) <= MAX_AMOUNT


CELL_CHECKS = {
    "required": lambda value: not value,
    "date-format": invalid_date,
    "numeric-range": invalid_amount,
}


def read_csv(source: TextIO) -> CsvData:
    reader = csv.reader(source, strict=True)
    header = tuple(name.strip() for name in next(reader, ()))
    if not header or "" in header or len(set(header)) != len(header):
        raise ValueError("CSV header must contain unique nonempty column names.")

    columns: dict[str, list[str]] = {name: [] for name in header}
    record_count = 0
    for row in reader:
        if not row:
            continue
        record_count += 1
        if len(row) != len(header):
            raise ValueError(
                f"CSV record {record_count} has {len(row)} fields. "
                f"Expected {len(header)}."
            )
        for values, value in zip(columns.values(), row):
            values.append(value.strip())
    return CsvData({name: tuple(values) for name, values in columns.items()}, record_count)


def profile_csv(data: CsvData) -> dict[str, ColumnProfile]:
    profile = {}
    for column, values in data.columns.items():
        counts = Counter(values)
        missing = counts.pop("", 0)
        profile[column] = ColumnProfile(missing, len(counts))
    return profile


def route_checks(
    profile: dict[str, ColumnProfile], record_count: int
) -> tuple[list[Rule], list[Rule]]:
    active, skipped = [], []
    for rule in RULES:
        stats = profile.get(rule.column)
        if stats is None:
            skipped.append(rule)
        elif rule.name == "required" and stats.missing == 0:
            continue
        elif rule == DUPLICATE_KEY and stats.distinct == record_count - stats.missing:
            continue
        else:
            active.append(rule)
    return active, skipped


def duplicate_groups(values: Iterable[str]) -> Iterator[tuple[int, ...]]:
    groups = defaultdict(list)
    for record, value in enumerate(values, start=1):
        if value:
            groups[value].append(record)
    for records in groups.values():
        if len(records) > 1:
            yield tuple(records)


def propose_findings(data: CsvData, rules: Iterable[Rule]) -> list[Finding]:
    findings = []
    for rule in rules:
        values = data.columns[rule.column]
        if rule == DUPLICATE_KEY:
            findings.extend(Finding(rule, records) for records in duplicate_groups(values))
        else:
            fails = CELL_CHECKS[rule.name]
            findings.extend(
                Finding(rule, (record,))
                for record, value in enumerate(values, start=1)
                if fails(value)
            )
    return findings


def matches_source(
    data: CsvData, finding: Finding, key_counts: Counter[str]
) -> bool:
    rule, records = finding.rule, finding.records
    values = data.columns.get(rule.column)
    if rule not in RULES or values is None or not records:
        return False
    if any(not 1 <= record <= data.record_count for record in records):
        return False

    value = values[records[0] - 1]
    if rule == DUPLICATE_KEY:
        return (
            bool(value)
            and 1 < len(records) == key_counts[value]
            and len(set(records)) == len(records)
            and all(values[record - 1] == value for record in records)
        )
    return len(records) == 1 and CELL_CHECKS[rule.name](value)


def verify_findings(
    data: CsvData, candidates: Sequence[Finding]
) -> tuple[list[Finding], list[Finding]]:
    key_counts: Counter[str] = Counter()
    if any(finding.rule == DUPLICATE_KEY for finding in candidates):
        key_counts.update(data.columns.get(DUPLICATE_KEY.column, ()))

    verified, needs_review = [], []
    for finding in dict.fromkeys(candidates):
        if matches_source(data, finding, key_counts):
            verified.append(finding)
        else:
            needs_review.append(finding)
    return verified, needs_review


def markdown_label(text: str) -> str:
    text = escape(" ".join(text.splitlines()), quote=False)
    return re.sub(r"[\\`*\[\]|~]", lambda match: f"&#{ord(match[0])};", text)


def render_report(
    profile: dict[str, ColumnProfile],
    record_count: int,
    verified: Sequence[Finding],
    needs_review: Sequence[Finding],
    skipped: Sequence[Rule],
) -> str:
    keys = [
        markdown_label(column)
        for column, stats in profile.items()
        if record_count and stats.missing == 0 and stats.distinct == record_count
    ]
    lines = [
        "# Data Checkpoint report",
        "",
        "## Profile",
        "",
        f"**Data records** {record_count}",
        "",
        f"**Candidate keys** {', '.join(keys) or 'None'}",
        "",
        "| Column | Missing | Distinct nonblank |",
        "| --- | ---: | ---: |",
    ]
    for column, stats in profile.items():
        lines.append(f"| {markdown_label(column)} | {stats.missing} | {stats.distinct} |")

    affected = {record for finding in verified for record in finding.records}
    lines.extend(
        [
            "",
            "## Verified findings",
            "",
            f"**Findings** {len(verified)} · **Affected records** {len(affected)}",
        ]
    )
    if verified:
        lines.extend(
            [
                "",
                "Record numbers start at 1 after the header and exclude empty lines.",
                "",
                "| Rule | Column | Count | Records |",
                "| --- | --- | ---: | --- |",
            ]
        )
        for finding in verified:
            records = ", ".join(map(str, finding.records))
            lines.append(
                f"| {finding.rule.name} | {finding.rule.column} | "
                f"{len(finding.records)} | {records} |"
            )

    lines.extend(["", "## Needs human review", ""])
    for finding in needs_review:
        rule = markdown_label(finding.rule.name)
        column = markdown_label(finding.rule.column)
        records = ", ".join(map(str, finding.records)) or "unspecified"
        lines.append(f"- Could not verify {rule} on {column} for records {records}.")
    for rule in skipped:
        lines.append(f"- Skipped {rule.name} because column {rule.column} is missing.")
    if not needs_review and not skipped:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def audit_csv(source: TextIO) -> str:
    data = read_csv(source)
    profile = profile_csv(data)
    active, skipped = route_checks(profile, data.record_count)
    verified, needs_review = verify_findings(data, propose_findings(data, active))
    return render_report(profile, data.record_count, verified, needs_review, skipped)


def write_report(destination: Path, report: str) -> None:
    temp = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=destination.parent, delete=False
    )
    temp_path = Path(temp.name)
    try:
        with temp:
            temp.write(report)
        temp_path.replace(destination)
    finally:
        temp_path.unlink(missing_ok=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m data_checkpoint",
        description="Check an orders CSV and write a Markdown report.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Check the bundled synthetic orders.")
    demo.set_defaults(source=Path(__file__).with_name("demo_orders.csv"))
    check = commands.add_parser("check", help="Check a local orders CSV.")
    check.add_argument("source", type=Path, help="Path to the input CSV.")
    for command in (demo, check):
        command.add_argument("--report", type=Path, required=True, help="Markdown output path.")
    args = parser.parse_args(argv)

    try:
        if args.report.exists() and args.source.samefile(args.report):
            raise ValueError("The report path must differ from the input CSV.")
        with args.source.open(encoding="utf-8-sig", newline="") as source:
            report = audit_csv(source)
        write_report(args.report, report)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")

    print(f"Wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
