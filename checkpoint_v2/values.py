import re
from datetime import date
from decimal import Decimal

from .model import Column, NumberPolicy, Scalar

NUMERIC = {"integer", "decimal", "currency"}
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
DIGITS = re.compile(r"[0-9]+")
MAX_INTEGRAL_DIGITS = 18
MAX_SCALE = 6


def parse_date(value: str) -> date | None:
    if ISO_DATE.fullmatch(value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return None


def parse_number(value: str, policy: NumberPolicy, *, integer: bool = False) -> Decimal | None:
    sign = ""
    if value.startswith(("-", "+")):
        sign, value = value[0], value[1:]
    whole, mark, fraction = value.partition(policy.decimal_mark)
    if mark and (integer or not DIGITS.fullmatch(fraction) or len(fraction) > MAX_SCALE):
        return None
    if not whole:
        if not mark:
            return None
        whole = "0"
    grouping = policy.grouping_mark
    if grouping and grouping in whole:
        groups = whole.split(grouping)
        if not 1 <= len(groups[0]) <= 3 or any(len(part) != 3 for part in groups[1:]):
            return None
        whole = "".join(groups)
    if not DIGITS.fullmatch(whole) or len(whole) > MAX_INTEGRAL_DIGITS:
        return None
    return Decimal(f"{sign}{whole}.{fraction}" if mark else f"{sign}{whole}")


def interpret(value: str, column: Column, policy: NumberPolicy) -> Scalar | None:
    if column.kind == "text":
        return value
    if column.kind == "date":
        return parse_date(value)
    if column.kind == "currency":
        if column.prefix is None or not value.startswith(column.prefix):
            return None
        value = value[len(column.prefix):].lstrip(" ")
    return parse_number(value, policy, integer=column.kind == "integer")
