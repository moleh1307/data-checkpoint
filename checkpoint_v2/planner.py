from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Protocol

from .inputs import is_missing, read_json
from .model import (
    MAX_PROPOSALS, MIN_SUPPORT, CheckpointError, Column, Dataset, Event, Review, Rule, RunState, Schema,
)
from .schema import parse_proposals
from .values import NUMERIC, parse_date, parse_number


@dataclass(frozen=True)
class Context:
    preview: Dataset
    schema: Schema


@dataclass(frozen=True)
class Draft:
    payload: object
    truncated: bool = False


@dataclass(frozen=True)
class Deadline:
    expires_at: float
    now: Callable[[], float]

    def check(self) -> None:
        if self.now() >= self.expires_at:
            raise TimeoutError


class Planner(Protocol):
    name: str

    def propose(self, context: Context, deadline: Deadline) -> Draft: ...


class OfflinePlanner:
    name = "offline"

    def propose(self, context: Context, deadline: Deadline) -> Draft:
        data, schema = context.preview, context.schema
        proposals = []
        formula_columns = {"quantity", "unit_price", "discount", "total"}
        if formula_columns <= set(data.columns) and all(
            schema.columns.get(name, Column("decimal")).kind in NUMERIC for name in formula_columns
        ):
            proposals.append({
                "id": "inferred.total_balance", "op": "balance", "target": "total",
                "factors": ["quantity", "unit_price"], "subtract": ["discount"],
                "tolerance": "0.01",
            })
        for index, column in sorted(enumerate(data.columns), key=lambda item: item[1]):
            deadline.check()
            if column in schema.columns:
                continue
            values = [
                row.fields[index] for row in data.rows if not is_missing(row.fields[index], schema)
            ]
            if len(values) < MIN_SUPPORT:
                continue
            dates = sum(parse_date(value) is not None for value in values)
            decimals = sum(parse_number(value, schema.numbers) is not None for value in values)
            kind, matches = ("date", dates) if dates > decimals else ("decimal", decimals)
            if matches >= MIN_SUPPORT and matches * 100 >= 80 * len(values):
                proposals.append({
                    "id": f"inferred.type.{len(proposals) + 1:02d}",
                    "op": "type", "column": column, "type": kind,
                })
        return Draft(
            {"version": 1, "proposals": proposals[:MAX_PROPOSALS]},
            truncated=len(proposals) > MAX_PROPOSALS,
        )


@dataclass(frozen=True)
class ProposalImport:
    path: Path
    name = "proposal_import"

    def propose(self, context: Context, deadline: Deadline) -> Draft:
        deadline.check()
        return Draft(read_json(self.path, "proposal"))


def plan(
    requested: Planner, context: Context, state: RunState, attempts: int, timeout_ms: int,
    now: Callable[[], float] = monotonic,
) -> tuple[Rule, ...]:
    providers = (requested,) if requested.name == "offline" else (requested, OfflinePlanner())
    for index, provider in enumerate(providers):
        if index:
            state.trace.append(Event("plan", "fallback", "use_bounded_offline_planner"))
            state.review.append(Review(
                "planner_fallback", "Can you supply an available, valid proposal document if needed?"
            ))
        for attempt in range(1, attempts + 1):
            state.trace.append(Event("plan", "attempt", provider.name, attempt=attempt))
            deadline = Deadline(now() + timeout_ms / 1000, now)
            try:
                draft = provider.propose(context, deadline)
                deadline.check()
                rules = parse_proposals(draft.payload, context.schema)
                deadline.check()
            except TimeoutError:
                reason = "planner_timeout"
                retryable = True
            except CheckpointError as error:
                reason = "planner_unavailable" if error.code == "unavailable" else "invalid_proposal"
                retryable = reason == "planner_unavailable"
                if not retryable:
                    state.review.append(Review("invalid_proposal", str(error)))
            except Exception:
                reason = "planner_failure"
                retryable = True
            else:
                state.used_planner = provider.name
                state.trace.append(Event("plan", "accepted", provider.name, attempt=attempt))
                if draft.truncated:
                    state.trace.append(Event("plan", "capped", "proposal_limit"))
                    state.review.append(Review(
                        "proposal_limit", "Which additional columns should be checked by an explicit schema?"
                    ))
                return rules
            outcome = "retry" if retryable and attempt < attempts else "failed"
            state.trace.append(Event("plan", outcome, reason, attempt=attempt))
            if outcome == "failed":
                break

    state.status = "incomplete"
    state.review.append(Review("no_plan", "Can you provide a valid proposal or use the offline planner?"))
    return ()
