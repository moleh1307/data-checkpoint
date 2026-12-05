import argparse
import sys
from pathlib import Path

from .engine import Options, audit
from .inputs import DELIMITERS, write_report
from .model import (
    MAX_PASSES, MAX_PLANNER_ATTEMPTS, MAX_PLANNER_TIMEOUT_MS, MAX_PREVIEW, CheckpointError,
    Event, Review, RunState,
)
from .planner import OfflinePlanner, ProposalImport
from .report import json_report, markdown


def _bounded(lower: int, upper: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            number = lower - 1
        if not lower <= number <= upper:
            raise argparse.ArgumentTypeError(f"expected an integer from {lower} to {upper}")
        return number
    return parse


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", type=Path, help="Local UTF-8 CSV to audit.")
    parser.add_argument("--schema", type=Path, help="Optional versioned schema JSON.")
    parser.add_argument("--reference", type=Path, help="Optional local reference CSV for drift rules.")
    delimiters = ("auto", *DELIMITERS)
    parser.add_argument("--delimiter", choices=delimiters, default="auto")
    parser.add_argument("--reference-delimiter", choices=delimiters, default="auto")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--planner", choices=("offline", "proposal"), default="offline")
    parser.add_argument("--proposal", type=Path, help="Local structured JSON for the proposal planner.")
    parser.add_argument("--preview-rows", type=_bounded(1, MAX_PREVIEW), default=5)
    parser.add_argument("--check-budget", type=_bounded(0, MAX_PASSES), default=MAX_PASSES)
    parser.add_argument("--planner-attempts", type=_bounded(1, MAX_PLANNER_ATTEMPTS), default=2)
    parser.add_argument("--planner-timeout-ms", type=_bounded(1, MAX_PLANNER_TIMEOUT_MS), default=250)


def _validate_destination(report: Path, inputs: tuple[Path | None, ...]) -> None:
    if report.is_symlink() or (report.exists() and not report.is_file()):
        raise CheckpointError("invalid_output", "The report must be a regular file or a new path.")
    destination = report.resolve()
    for path in inputs:
        if path is None:
            continue
        if destination == path.resolve() or (report.exists() and path.exists() and report.samefile(path)):
            raise CheckpointError("input_output_collision", "The report must differ from every input.")


def _diagnose(state: RunState, format_name: str) -> None:
    if format_name == "json":
        sys.stderr.write(json_report(state))
    elif state.review:
        item = state.review[-1]
        print(f"{item.code}: {item.question}", file=sys.stderr)


def _configuration_error(name: str, error: CheckpointError) -> RunState:
    state = RunState(name, status="configuration_error")
    state.review.append(Review(error.code, str(error)))
    state.trace.append(Event("configure", "refused", error.code))
    return state


def run_audit(args: argparse.Namespace) -> int:
    planner_name = "proposal_import" if args.planner == "proposal" else "offline"
    try:
        if (args.proposal is not None) != (args.planner == "proposal"):
            raise CheckpointError("planner_options", "Use --planner proposal together with --proposal.")
        _validate_destination(args.report, (args.source, args.schema, args.reference, args.proposal))
    except (OSError, RuntimeError, CheckpointError) as error:
        if not isinstance(error, CheckpointError):
            error = CheckpointError("invalid_output", "Could not validate the report path.")
        _diagnose(_configuration_error(planner_name, error), args.format)
        return 2

    provider = ProposalImport(args.proposal) if args.proposal is not None else OfflinePlanner()
    options = Options(
        args.delimiter, args.reference_delimiter, args.preview_rows, args.check_budget,
        args.planner_attempts, args.planner_timeout_ms,
    )
    state = audit(args.source, args.schema, args.reference, provider, options)
    if state.status in {"configuration_error", "parse_error"}:
        _diagnose(state, args.format)
        return 2

    report = json_report(state) if args.format == "json" else markdown(state)
    try:
        write_report(args.report, report, replace=state.status == "complete")
    except FileExistsError:
        if state.status == "incomplete":
            state.review.append(Review(
                "preserved_report", "Can you choose a new path for the incomplete report?"
            ))
            state.trace.append(Event("output", "preserved", "existing_report"))
            _diagnose(state, args.format)
            return 1
        _diagnose(_configuration_error(
            planner_name, CheckpointError("output_error", "Could not publish the report.")
        ), args.format)
        return 2
    except OSError:
        _diagnose(_configuration_error(
            planner_name, CheckpointError("output_error", "Could not publish the report.")
        ), args.format)
        return 2
    print("Audit complete." if state.status == "complete" else "Audit incomplete. See the report.")
    return 0 if state.status == "complete" else 1
