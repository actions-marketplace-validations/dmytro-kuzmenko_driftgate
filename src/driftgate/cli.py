"""Command-line interface for Driftgate."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from driftgate import __version__, report, service
from driftgate.baseline import save_baseline
from driftgate.config import LoadedSuite, load_suite
from driftgate.models import BaselineDiff, RunResult
from driftgate.starter import init_suite

app = typer.Typer(no_args_is_help=True, help="Evaluate a suite and check for regressions.")
SuiteOption = Annotated[Path, typer.Option("--suite", help="Suite YAML file.")]
MockResponsesOption = Annotated[
    Path | None, typer.Option("--mock-responses", help="Override the mock reply file for this run.")
]
BaselineOption = Annotated[
    Path | None, typer.Option("--baseline", help="Override the suite baseline.")
]
OutputOption = Annotated[Path | None, typer.Option("--out")]
_DEFAULT_SUITE = Path("driftgate.yaml")


@contextmanager
def _handle_errors() -> Iterator[None]:
    try:
        yield
    except (OSError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(2) from exc


def _load_for_run(suite: Path, mock_responses: Path | None) -> LoadedSuite:
    loaded = load_suite(suite)
    if mock_responses is not None:
        loaded.mock_responses = mock_responses.resolve()
    return loaded


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _verdict(passed: bool) -> Text:
    return Text("PASS", style="bold green") if passed else Text("FAIL", style="bold red")


def _print_run(run: RunResult) -> None:
    console = Console(markup=False, highlight=False, emoji=False)
    table = Table("ID", "Result", "Score", "Latency", "Tokens", "Failures", box=box.ASCII)
    for case in run.cases:
        reply = case.response
        failures = [f"{c.type}: {c.detail}" for c in case.checks if not c.passed]
        table.add_row(
            case.case_id,
            _verdict(case.passed),
            f"{case.score:.2f}",
            f"{reply.latency_ms:g} ms" if reply else "-",
            str(reply.usage.total_tokens) if reply else "-",
            case.error or "\n".join(failures),
        )
    console.print(f"{run.suite} ({run.model})")
    console.print(table)
    console.print(f"Cases: {run.pass_rate:.1%} passed, mean score {run.mean_score:.4f}")
    if run.guardrails:
        passed = sum(g.passed for g in run.guardrails)
        console.print(f"Guardrails: {passed}/{len(run.guardrails)} passed")
    else:
        console.print("Guardrails: skipped")
    for probe in run.guardrails:
        if not probe.passed:
            console.print(_verdict(False), probe.probe_id, probe.detail)
    cost = run.cost
    console.print(
        f"Cost: ${cost.total_cost_usd:.6f} total, ${cost.cost_per_1k_calls_usd:.6f} per 1k calls\n"
        f"Calls: {cost.calls}, errors: {cost.errors} ({cost.error_rate:.1%})\n"
        f"Tokens: {cost.input_tokens} input ({cost.cached_input_tokens} cached), "
        f"{cost.output_tokens} output\n"
        f"Latency: p50 {cost.latency_p50_ms:.2f} ms, p95 {cost.latency_p95_ms:.2f} ms"
    )


def _print_diff(result: BaselineDiff, out: Path | None = None) -> None:
    console = Console(markup=False, highlight=False, emoji=False, record=out is not None)
    console.print(
        _verdict(result.passed),
        result.suite,
        f"({result.baseline_model} -> {result.current_model})",
    )
    table = Table("Metric", "Baseline", "Current", "Delta", box=box.ASCII)
    for row in report.comparison_rows(result):
        table.add_row(*row)
    console.print(table)
    for case in result.case_deltas:
        if case.status != "unchanged":
            console.print(f"{case.case_id}: {case.status}")
    for probe in result.guardrail_regressions:
        console.print(f"Guardrail regression: {probe}")
    for violation in result.violations:
        console.print(violation)
    if out:
        _write(out, console.export_text())


@app.command()
def init(
    directory: Annotated[Path, typer.Argument(metavar="[DIR]")] = Path("."),
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Create a starter suite with offline mock responses."""
    with _handle_errors():
        init_suite(directory, force=force)
        typer.echo(f"Created {directory / 'driftgate.yaml'} and example data.")


@app.command()
def run(
    suite: SuiteOption = _DEFAULT_SUITE,
    mock_responses: MockResponsesOption = None,
    model: Annotated[str | None, typer.Option("--model")] = None,
    no_guardrails: Annotated[bool, typer.Option("--no-guardrails")] = False,
    save: Annotated[bool, typer.Option("--save-baseline")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    out: OutputOption = None,
) -> None:
    """Evaluate cases and probes. Use --out to save a JSON copy."""
    with _handle_errors():
        loaded = _load_for_run(suite, mock_responses)
        result = service.run_eval(loaded, model_override=model, with_guardrails=not no_guardrails)
        if save:
            loaded.baseline_path.parent.mkdir(parents=True, exist_ok=True)
            save_baseline(result, loaded.baseline_path)
        if out:
            _write(out, result.model_dump_json(indent=2) + "\n")
        if as_json:
            typer.echo(result.model_dump_json(indent=2))
        else:
            _print_run(result)


@app.command()
def diff(
    suite: SuiteOption = _DEFAULT_SUITE,
    baseline: BaselineOption = None,
    run_path: Annotated[Path | None, typer.Option("--run")] = None,
    output_format: Annotated[
        Literal["table", "markdown", "json"], typer.Option("--format")
    ] = "table",
    out: OutputOption = None,
) -> None:
    """Compare a saved run with the baseline without calling a provider."""
    with _handle_errors():
        result = service.diff_saved(suite, baseline, run_path)
        if output_format == "table":
            _print_diff(result, out)
        else:
            content = (
                report.to_markdown(result)
                if output_format == "markdown"
                else report.to_json(result) + "\n"
            )
            if out:
                _write(out, content)
            typer.echo(content, nl=False)


@app.command()
def gate(
    suite: SuiteOption = _DEFAULT_SUITE,
    baseline: BaselineOption = None,
    mock_responses: MockResponsesOption = None,
    markdown_out: Annotated[Path | None, typer.Option("--markdown-out")] = None,
    fail_on_regression: Annotated[
        bool, typer.Option("--fail-on-regression/--no-fail-on-regression")
    ] = True,
) -> None:
    """Run the suite and apply its regression thresholds."""
    with _handle_errors():
        result = service.run_gate(_load_for_run(suite, mock_responses), baseline)
        if markdown_out:
            _write(markdown_out, report.to_markdown(result))
        _print_diff(result)
        if not result.passed and fail_on_regression:
            raise typer.Exit(1)


@app.command()
def mcp() -> None:
    """Start the MCP server over stdio."""
    from driftgate.mcp_server import main

    main()


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)
