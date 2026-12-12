"""Command-line workflows with the offline starter suite."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from driftgate import __version__
from driftgate.cli import app

runner = CliRunner()


def test_gate_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init"]).exit_code == 0
    run = runner.invoke(app, ["run", "--save-baseline"])
    assert run.exit_code == 0, run.output
    assert "Guardrails: 12/12 passed" in run.output
    assert "Cost:" in run.output and "Tokens" in run.output
    assert Path("baseline.json").is_file()
    diff = runner.invoke(app, ["diff"])
    assert diff.exit_code == 0 and "PASS" in diff.output
    gate = runner.invoke(app, ["gate"])
    assert gate.exit_code == 0 and "PASS" in gate.output

    replies = Path("mock_responses.yaml")
    replies.write_text(
        replies.read_text(encoding="utf-8").replace("Rome", "Paris"), encoding="utf-8"
    )
    gate = runner.invoke(app, ["gate", "--markdown-out", "review/report.md"])
    assert gate.exit_code == 1, gate.output
    assert "FAIL" in gate.output and "capital" in gate.output
    markdown = Path("review/report.md").read_text(encoding="utf-8")
    assert "**FAIL**" in markdown and "capital" in markdown
    advisory = runner.invoke(app, ["gate", "--no-fail-on-regression"])
    assert advisory.exit_code == 0 and "FAIL" in advisory.output
    failed = runner.invoke(app, ["run"])
    assert "FAIL" in failed.output and "contain" in failed.output


def test_init_checks_all_files_before_writing(tmp_path: Path) -> None:
    existing = tmp_path / "mock_responses.yaml"
    existing.write_text("keep", encoding="utf-8")
    result = runner.invoke(app, ["init", str(tmp_path)])
    assert result.exit_code == 2 and "--force" in result.output
    assert existing.read_text(encoding="utf-8") == "keep"
    assert not (tmp_path / "cases.jsonl").exists()
    assert runner.invoke(app, ["init", str(tmp_path), "--force"]).exit_code == 0
    assert existing.read_text(encoding="utf-8") != "keep"


def test_output_formats_and_explicit_paths(tmp_path: Path) -> None:
    assert runner.invoke(app, ["init", str(tmp_path)]).exit_code == 0
    suite = tmp_path / "driftgate.yaml"
    suite.write_text(
        suite.read_text(encoding="utf-8").replace("baseline.json", "snapshots/base.json"),
        encoding="utf-8",
    )
    saved = tmp_path / "copy.json"
    result = runner.invoke(
        app,
        [
            "run",
            "--suite",
            str(suite),
            "--model",
            "mock-override",
            "--no-guardrails",
            "--save-baseline",
            "--json",
            "--out",
            str(saved),
        ],
    )
    assert result.exit_code == 0, result.output
    run = json.loads(result.stdout)
    assert run == json.loads(saved.read_bytes())
    assert run["model"] == "mock-override" and run["guardrails"] == []
    baseline = (tmp_path / "snapshots/base.json").rename(tmp_path / "other.json")
    (tmp_path / ".driftgate/latest.json").unlink()
    args = ["diff", "--suite", str(suite), "--baseline", str(baseline), "--run", str(saved)]
    for fmt in ("json", "markdown", "table"):
        out = tmp_path / f"report.{fmt}"
        diff = runner.invoke(app, [*args, "--format", fmt, "--out", str(out)])
        assert diff.exit_code == 0, diff.output
        assert out.read_text(encoding="utf-8") == diff.stdout
        if fmt == "json":
            assert json.loads(diff.stdout)["passed"]
        else:
            assert "PASS" in diff.stdout


def test_usage_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["version"]).stdout.strip() == __version__
    assert runner.invoke(app, ["run"]).exit_code == 2
    assert runner.invoke(app, ["diff", "--format", "bad"]).exit_code == 2
    assert runner.invoke(app, ["init"]).exit_code == 0
    gate = runner.invoke(app, ["gate"])
    assert gate.exit_code == 2 and "baseline.json" in gate.output
    assert not Path(".driftgate").exists()
    Path("mock_responses.yaml").write_text("capital: {latency_ms: -1}", encoding="utf-8")
    run = runner.invoke(app, ["run"])
    assert run.exit_code == 2 and "mock_responses.yaml" in run.output and "latency_ms" in run.output
