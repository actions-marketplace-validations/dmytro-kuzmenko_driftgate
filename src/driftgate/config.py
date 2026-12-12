"""Load suite configuration and datasets relative to the suite file."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from driftgate.models import EvalCase, EvalSuite, GuardrailCategory, Message


class GuardrailOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    categories: list[GuardrailCategory] | None = None
    probes_file: Path | None = None


class LoadedSuite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite: EvalSuite
    suite_path: Path
    cases_file: Path | None = None
    system_prompt: str | None = None
    guardrails: GuardrailOptions = Field(default_factory=GuardrailOptions)
    pricing_file: Path | None = None
    mock_responses: Path | None = None
    baseline_path: Path = Field(default=Path("baseline.json"), alias="baseline")

    @property
    def latest_path(self) -> Path:
        return self.suite_path.parent / ".driftgate" / "latest.json"


@contextmanager
def file_errors(path: Path, line: int | None = None) -> Iterator[None]:
    """Identify the source of a parse error without dumping the input."""
    source = f"{path}:{line}" if line else str(path)
    try:
        yield
    except ValidationError as exc:
        details = [
            f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
            for error in exc.errors(include_input=False)
        ]
        raise ValueError(f"{source}: {'; '.join(details)}") from exc
    except (yaml.YAMLError, ValueError, re.error) as exc:
        raise ValueError(f"{source}: {exc}") from exc


def _read_cases(path: Path) -> list[EvalCase]:
    cases = []
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                with file_errors(path, number):
                    cases.append(EvalCase.model_validate_json(line))
    return cases


def load_suite(suite_path: str | Path = "driftgate.yaml") -> LoadedSuite:
    """Load a YAML suite without expanding environment variables."""
    path = Path(suite_path).resolve()
    root = path.parent
    with file_errors(path):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected a YAML mapping")
        if ("cases" in data) == ("cases_file" in data):
            raise ValueError("Specify exactly one of cases or cases_file")
        if "cases_file" in data:
            if not isinstance(data["cases_file"], str) or not data["cases_file"].strip():
                raise ValueError("cases_file must be a path")
            data["cases_file"] = (root / data["cases_file"]).resolve()
            data["cases"] = _read_cases(data["cases_file"])

        suite = {key: data.pop(key) for key in EvalSuite.model_fields if key in data}
        loaded = LoadedSuite.model_validate({**data, "suite": suite, "suite_path": path})
        if loaded.suite.concurrency < 1:
            raise ValueError("concurrency must be positive")
        seen: set[str] = set()
        for case in loaded.suite.cases:
            if case.id in seen:
                raise ValueError(f"Duplicate cases.id: {case.id}")
            seen.add(case.id)
            if loaded.system_prompt is not None:
                case.messages.insert(0, Message(role="system", content=loaded.system_prompt))

    loaded.baseline_path = (root / loaded.baseline_path).resolve()
    if loaded.pricing_file:
        loaded.pricing_file = (root / loaded.pricing_file).resolve()
    if loaded.mock_responses:
        loaded.mock_responses = (root / loaded.mock_responses).resolve()
    if loaded.guardrails.probes_file:
        loaded.guardrails.probes_file = (root / loaded.guardrails.probes_file).resolve()
    return loaded
