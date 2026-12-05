import csv
import io
import json
import os
import re
import stat
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import (
    MAX_BYTES,
    MAX_CELLS,
    MAX_COLUMNS,
    MAX_FIELD,
    MAX_JSON_BYTES,
    MAX_ROWS,
    CheckpointError,
    ColumnProfile,
    Dataset,
    Locator,
    Profile,
    Record,
    Schema,
)

DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|"}
_HEADER_SEPARATORS = re.compile(r"[\s-]+")


def normalize_column(name: str) -> str:
    return _HEADER_SEPARATORS.sub("_", unicodedata.normalize("NFKC", name).strip().casefold())


def valid_column_name(name: str) -> bool:
    return bool(
        name.strip()
        and len(name) <= 80
        and not any(unicodedata.category(char).startswith("C") for char in name)
        and len(normalize_column(name)) <= 80
    )


def local_bytes(path: Path, limit: int, role: str) -> bytes:
    """Read from a bounded regular file, including when a path is a symlink."""
    try:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        descriptor = os.open(path, flags)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise CheckpointError("not_regular", f"{role} must be a regular local file.")
            if info.st_size > limit:
                raise CheckpointError("byte_limit", f"{role} exceeds the {limit}-byte limit.")
            with os.fdopen(descriptor, "rb", closefd=False) as source:
                payload = source.read(limit + 1)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise CheckpointError("unavailable", f"Could not read {role} as a local file.") from error
    if len(payload) > limit:
        raise CheckpointError("byte_limit", f"{role} exceeds the {limit}-byte limit.")
    return payload


def decode(payload: bytes, role: str) -> str:
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CheckpointError(
            "invalid_encoding", f"{role} must be UTF-8. Invalid byte near offset {error.start}."
        ) from error


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise CheckpointError("duplicate_json_key", "JSON object contains a duplicate key.")
        obj[key] = value
    return obj


def _reject_json_constant(value: str) -> None:
    raise CheckpointError("invalid_json", "JSON nonfinite constants are unsupported.")


def read_json(path: Path, role: str) -> object:
    text = decode(local_bytes(path, MAX_JSON_BYTES, role), role)
    try:
        return json.loads(
            text, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant
        )
    except (ValueError, RecursionError) as error:
        if isinstance(error, CheckpointError):
            raise
        raise CheckpointError("invalid_json", f"{role} is not valid bounded JSON.") from error


def _reader(text: str, delimiter: str) -> csv.reader:
    return csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)


def _choose_delimiter(text: str, choice: str) -> str:
    if choice != "auto":
        if choice not in DELIMITERS:
            raise CheckpointError("unsupported_delimiter", "Use comma, semicolon, tab, or pipe.")
        return choice
    candidates = []
    for name, char in DELIMITERS.items():
        try:
            header = next(_reader(text, char), ())
        except csv.Error:
            continue
        if len(header) > 1:
            candidates.append(name)
    if len(candidates) != 1:
        reason = "ambiguous_delimiter" if candidates else "unknown_delimiter"
        raise CheckpointError(reason, "Could not identify one delimiter. Set the delimiter explicitly.")
    return candidates[0]


def read_csv(path: Path, choice: str = "auto", role: str = "input CSV") -> Dataset:
    text = decode(local_bytes(path, MAX_BYTES, role), role)
    if not text.strip():
        raise CheckpointError("empty_csv", f"{role} contains no CSV header.")
    delimiter = _choose_delimiter(text, choice)
    reader = _reader(text, DELIMITERS[delimiter])
    rows = []
    try:
        raw_header = next(reader, ())
        if not raw_header or any(not valid_column_name(name) for name in raw_header):
            raise CheckpointError("invalid_header", f"{role} contains a blank or invalid header.")
        if len(raw_header) > MAX_COLUMNS:
            raise CheckpointError("column_limit", f"{role} exceeds the {MAX_COLUMNS}-column limit.")
        columns = tuple(normalize_column(name) for name in raw_header)
        if len(set(raw_header)) != len(raw_header):
            raise CheckpointError("duplicate_header", f"{role} contains duplicate headers.")
        if len(set(columns)) != len(columns):
            raise CheckpointError("header_collision", f"{role} contains colliding normalized headers.")
        last_line = reader.line_num
        for fields in reader:
            first_line, last_line = last_line + 1, reader.line_num
            if not fields:
                continue
            record = len(rows) + 1
            if record > MAX_ROWS:
                raise CheckpointError("row_limit", f"{role} exceeds the {MAX_ROWS}-record limit.")
            if len(fields) != len(columns):
                raise CheckpointError(
                    "ragged_row",
                    f"{role} record {record} has {len(fields)} fields. Expected {len(columns)}."
                )
            if record * len(columns) > MAX_CELLS:
                raise CheckpointError("cell_limit", f"{role} exceeds the {MAX_CELLS}-cell limit.")
            if any(len(value) > MAX_FIELD for value in fields):
                raise CheckpointError("field_limit", f"{role} record {record} exceeds the field limit.")
            rows.append(Record(Locator(record, first_line, last_line), tuple(v.strip() for v in fields)))
    except csv.Error as error:
        raise CheckpointError(
            "malformed_csv", f"{role} has invalid quoting or an oversized field near line {reader.line_num}."
        ) from error
    return Dataset(columns, tuple(rows), delimiter)


def is_missing(value: str, schema: Schema) -> bool:
    return not value or value in schema.null_values


def profile(data: Dataset, schema: Schema, preview_size: int) -> Profile:
    profiles = []
    for position, name in sorted(enumerate(data.columns), key=lambda item: item[1]):
        blank = sentinel = 0
        distinct = set()
        for record in data.rows:
            value = record.fields[position]
            if not value:
                blank += 1
            elif value in schema.null_values:
                sentinel += 1
            else:
                distinct.add(value)
        profiles.append(ColumnProfile(
            name, blank, sentinel, len(distinct), bool(data.rows) and len(distinct) == len(data.rows)
        ))
    return Profile(
        len(data.rows), tuple(profiles), min(preview_size, len(data.rows)), data.delimiter
    )


def write_report(destination: Path, report: str, *, replace: bool = True) -> None:
    temp = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=destination.parent, delete=False
    )
    temp_path = Path(temp.name)
    try:
        with temp:
            temp.write(report)
        if replace:
            temp_path.replace(destination)
        else:
            # A concurrent writer may have published a valid report since validation.
            destination.hardlink_to(temp_path)
    finally:
        temp_path.unlink(missing_ok=True)
