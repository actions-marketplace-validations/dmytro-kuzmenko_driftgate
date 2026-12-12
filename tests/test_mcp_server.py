"""MCP tools work both as functions and through the SDK."""

import json
from pathlib import Path

from driftgate import mcp_server
from driftgate.baseline import save_baseline
from driftgate.models import RunResult
from driftgate.starter import init_suite


def test_tool_functions(tmp_path: Path) -> None:
    init_suite(tmp_path)
    path = str(tmp_path / "driftgate.yaml")
    run = mcp_server.run_eval_suite(path, model="mock-2", include_guardrails=False)
    assert run["model"] == "mock-2" and not run["guardrails"]
    assert all(case["passed"] for case in run["cases"])
    save_baseline(RunResult.model_validate(run), tmp_path / "baseline.json")
    comparison = mcp_server.diff_baseline(path)
    assert comparison["diff"]["passed"] and "**PASS**" in comparison["markdown"]
    impact = mcp_server.estimate_cost_impact(path, "gpt-4o")
    assert impact["candidate_cost_per_1k_calls_usd"] > 0
    probes = mcp_server.run_guardrails(path, categories=["secret_leakage"])
    assert not probes["cases"] and len(probes["guardrails"]) == 3
    assert all(probe["category"] == "secret_leakage" for probe in probes["guardrails"])
    for result in (run, comparison, impact, probes):
        assert result["summary"]
        assert json.loads(json.dumps(result, allow_nan=False)) == result


async def test_registered_tools(tmp_path: Path) -> None:
    tools = await mcp_server.mcp.list_tools()
    assert sorted(tool.name for tool in tools) == [
        "diff_baseline",
        "estimate_cost_impact",
        "run_eval_suite",
        "run_guardrails",
    ]
    init_suite(tmp_path)
    await mcp_server.mcp.call_tool(
        "run_eval_suite", {"suite_path": str(tmp_path / "driftgate.yaml")}
    )
    latest = tmp_path / ".driftgate/latest.json"
    assert RunResult.model_validate_json(latest.read_bytes()).guardrail_pass_rate == 1
