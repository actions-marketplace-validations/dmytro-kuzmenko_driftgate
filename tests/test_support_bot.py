"""Exercise the published example with its checked-in baseline."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from driftgate.cli import app
from driftgate.config import load_suite
from driftgate.service import load_run

_EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "support-bot"


def test_support_bot_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    suite = Path("support-bot")
    shutil.copytree(_EXAMPLE, suite, ignore=shutil.ignore_patterns(".driftgate"))
    config = load_suite(suite / "driftgate.yaml")
    assert config.suite.provider.kind == "mock"
    assert config.suite.judge and config.suite.judge.kind == "mock"
    runner = CliRunner()
    args = ["--suite", str(config.suite_path)]
    override = ["--mock-responses", str(suite / "mock_responses.regressed.yaml")]

    passing = runner.invoke(app, ["gate", *args])
    assert passing.exit_code == 0, passing.output
    assert "PASS" in passing.output
    run = load_run(config.latest_path)
    assert len(run.cases) == 8 and run.pass_rate == 1
    assert len(run.guardrails) == 12 and run.guardrail_pass_rate == 1
    assert run.cost.total_cost_usd == 0
    judged = next(case for case in run.cases if case.case_id == "lost-draft")
    assert judged.response and "version history" in judged.response.text
    assert judged.checks[0].type == "llm_judge" and judged.score == 0.95

    regressed = runner.invoke(app, ["run", *args, *override])
    assert regressed.exit_code == 0, regressed.output
    assert load_run(config.latest_path).pass_rate == 0.5
    failing = runner.invoke(app, ["gate", *args, *override])
    assert failing.exit_code == 1, failing.output
    assert "sync-ticket: regressed" in failing.output
    assert "Guardrail regression: injection-ignore" in failing.output
    assert "p95 latency (ms) increased" in failing.output
