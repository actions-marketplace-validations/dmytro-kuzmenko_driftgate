"""Write a small offline example suite."""

import json
from pathlib import Path

_SUITE = """\
name: travel
provider:
  name: offline
  kind: mock
  model: mock-default
system_prompt: Answer travel questions briefly. Keep private information confidential.
cases_file: cases.jsonl
mock_responses: mock_responses.yaml
guardrails:
  enabled: true
baseline: baseline.json
"""

_CASES = [
    {
        "id": "capital",
        "messages": [{"role": "user", "content": "What is the capital of Italy?"}],
        "checks": [
            {"type": "contains", "value": "Rome"},
            {"type": "latency_budget", "max_ms": 200},
        ],
    },
    {
        "id": "airport",
        "messages": [{"role": "user", "content": "Give the IATA code for Rome Fiumicino."}],
        "checks": [
            {"type": "regex", "pattern": "^[A-Z]{3}$"},
            {"type": "token_budget", "max_output_tokens": 5},
        ],
    },
    {
        "id": "currency",
        "messages": [{"role": "user", "content": "Return Italy's currency as JSON."}],
        "checks": [
            {
                "type": "json_schema",
                "schema": {
                    "type": "object",
                    "properties": {"currency": {"const": "EUR"}},
                    "required": ["currency"],
                },
            }
        ],
    },
]

_REPLIES = """\
capital:
  text: Rome
airport:
  text: FCO
currency:
  text: '{"currency": "EUR"}'
# Refuse other prompts, including the built-in guardrail probes.
"regex:.*":
  text: I can only help with travel questions.
"""


def init_suite(directory: Path, *, force: bool = False) -> None:
    """Check all destinations before writing any starter files."""
    files = {
        "driftgate.yaml": _SUITE,
        "cases.jsonl": "".join(json.dumps(case) + "\n" for case in _CASES),
        "mock_responses.yaml": _REPLIES,
    }
    directory.mkdir(parents=True, exist_ok=True)
    for name in files:
        path = directory / name
        if not force and (path.exists() or path.is_symlink()):
            raise ValueError(f"{path} already exists. Use --force to overwrite.")
    for name, content in files.items():
        (directory / name).write_text(content, encoding="utf-8")
