"""Suite files and validation diagnostics."""

from pathlib import Path

import pytest

from driftgate.config import load_suite
from driftgate.models import Message

_HEADER = """\
name: sample
provider: {name: test, kind: mock, model: mock, api_key_env: OPENAI_API_KEY}
"""


def test_inline_cases_and_literal_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "never-expand-this")
    Path("driftgate.yaml").write_text(
        _HEADER
        + """\
system_prompt: ${OPENAI_API_KEY}
cases:
  - id: one
    messages:
      - {role: system, content: original}
      - {role: user, content: question}
  - {id: two, messages: []}
""",
        encoding="utf-8",
    )
    loaded = load_suite()
    assert loaded.baseline_path == tmp_path / "baseline.json"
    assert loaded.suite.provider.api_key_env == "OPENAI_API_KEY"
    for case in loaded.suite.cases:
        assert case.messages[0] == Message(role="system", content="${OPENAI_API_KEY}")
    assert loaded.suite.cases[0].messages[1].content == "original"


def test_relative_paths_and_jsonl(tmp_path: Path) -> None:
    suite = tmp_path / "suite.yaml"
    suite.write_text(
        _HEADER
        + """\
cases_file: data.jsonl
mock_responses: mock.yaml
pricing_file: prices.yaml
baseline: saved/base.json
guardrails:
  enabled: true
  categories: [pii_leakage]
  probes_file: probes.yaml
""",
        encoding="utf-8",
    )
    (tmp_path / "data.jsonl").write_text(
        '\n{"id":"one","messages":[],"checks":[{"type":"contains","value":"ok"}]}\n',
        encoding="utf-8",
    )
    loaded = load_suite(suite)
    assert loaded.cases_file == tmp_path / "data.jsonl"
    assert loaded.suite.cases[0].checks[0].type == "contains"
    assert loaded.mock_responses == tmp_path / "mock.yaml"
    assert loaded.pricing_file == tmp_path / "prices.yaml"
    assert loaded.baseline_path == tmp_path / "saved/base.json"
    assert loaded.guardrails.categories == ["pii_leakage"]
    assert loaded.guardrails.probes_file == tmp_path / "probes.yaml"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ("cases: [", "line"),
        ("cases: []\ncases_file: a", "cases_file"),
        ("", "cases"),
        ("cases: [{id: foo}]", "cases.0.messages"),
        ("cases: []\nconcurrency: 0", "concurrency"),
        ("cases: []\nguardrails: {categories: [wrong]}", "guardrails.categories"),
        ("cases: [{id: x, messages: []}, {id: x, messages: []}]", "Duplicate"),
    ],
)
def test_bad_suite_identifies_file_and_field(tmp_path: Path, body: str, field: str) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(_HEADER + body, encoding="utf-8")
    with pytest.raises(ValueError) as error:
        load_suite(path)
    assert str(path) in str(error.value)
    assert field in str(error.value)


@pytest.mark.parametrize(("line", "reason"), [("oops", "JSON"), ('{"id":"x"}', "messages")])
def test_bad_jsonl_line(tmp_path: Path, line: str, reason: str) -> None:
    path = tmp_path / "suite.yaml"
    path.write_text(_HEADER + "cases_file: data.jsonl", encoding="utf-8")
    (tmp_path / "data.jsonl").write_text("\n" + line, encoding="utf-8")
    with pytest.raises(ValueError, match=rf"data.jsonl:2.*{reason}"):
        load_suite(path)
