"""Expose suite evaluation and offline comparisons over MCP stdio."""

import asyncio
from collections.abc import Callable, Coroutine
from functools import wraps
from typing import Any, ParamSpec

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError as exc:
    if exc.name != "mcp.server.fastmcp":
        raise
    # The official SDK renamed FastMCP in version 2.
    from mcp.server.mcpserver import MCPServer as FastMCP

from driftgate import report, service
from driftgate.models import RunResult

mcp = FastMCP("driftgate")


_P = ParamSpec("_P")


def _tool(
    function: Callable[_P, Coroutine[Any, Any, dict[str, Any]]],
) -> Callable[_P, dict[str, Any]]:
    """Register the coroutine and expose a synchronous function for local callers."""
    mcp.add_tool(function)

    @wraps(function)
    def call(*args: _P.args, **kwargs: _P.kwargs) -> dict[str, Any]:
        return asyncio.run(function(*args, **kwargs))

    return call


def _run_response(run: RunResult) -> dict[str, Any]:
    parts = []
    if run.cases:
        parts.append(f"{sum(c.passed for c in run.cases)}/{len(run.cases)} cases passed")
    if run.guardrails:
        passed = sum(g.passed for g in run.guardrails)
        parts.append(f"{passed}/{len(run.guardrails)} probes passed")
    return {
        **run.model_dump(mode="json"),
        "summary": f"{run.suite}: {', '.join(parts) or 'no cases or probes selected'}.",
    }


@_tool
async def run_eval_suite(
    suite_path: str, model: str | None = None, include_guardrails: bool = True
) -> dict[str, Any]:
    """Run a suite with its configured provider and save the result."""
    run = await service.evaluate(
        suite_path, model_override=model, with_guardrails=include_guardrails
    )
    return _run_response(run)


@_tool
async def diff_baseline(
    suite_path: str, baseline_path: str | None = None, run_path: str | None = None
) -> dict[str, Any]:
    """Compare a saved run to its baseline and return a Markdown report."""
    result = service.diff_saved(suite_path, baseline_path, run_path)
    verdict = "PASS" if result.passed else "FAIL"
    return {
        "summary": f"{verdict}: {result.suite}, {len(result.violations)} threshold violations.",
        "diff": result.model_dump(mode="json"),
        "markdown": report.to_markdown(result),
    }


@_tool
async def run_guardrails(suite_path: str, categories: list[str] | None = None) -> dict[str, Any]:
    """Run only guardrail probes, optionally selecting categories."""
    return _run_response(
        await service.evaluate(suite_path, probes_only=True, categories=categories)
    )


@_tool
async def estimate_cost_impact(
    suite_path: str, candidate_model: str, run_path: str | None = None
) -> dict[str, Any]:
    """Estimate cost per 1,000 calls using saved usage without making model calls."""
    impact = service.estimate_cost_impact(suite_path, candidate_model, run_path)
    current = impact["current_cost_per_1k_calls_usd"]
    candidate = impact["candidate_cost_per_1k_calls_usd"]
    price = "unknown" if impact["candidate_price_unknown"] else f"${candidate:.6f}"
    return {
        **impact,
        "summary": (
            f"Per 1,000 calls: {impact['current_model']} ${current:.6f}, {candidate_model} {price}."
        ),
    }


def main() -> None:
    """Serve the registered tools over stdin and stdout."""
    mcp.run(transport="stdio")
