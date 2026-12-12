"""Check response content, tool calls and resource budgets without a judge."""

import re

from jsonschema import SchemaError, ValidationError
from jsonschema.validators import validator_for
from referencing import Registry
from referencing.exceptions import Unresolvable

from driftgate.graders._json import parse_json
from driftgate.models import (
    CheckResult,
    CompletionResponse,
    ContainsCheck,
    JsonSchemaCheck,
    LatencyBudgetCheck,
    RegexCheck,
    TokenBudgetCheck,
    ToolCallCheck,
)


def _result(kind: str, passed: bool, failure: str) -> CheckResult:
    return CheckResult(
        type=kind, passed=passed, score=float(passed), detail="" if passed else failure
    )


def check_json_schema(check: JsonSchemaCheck, response: CompletionResponse) -> CheckResult:
    try:
        data = parse_json(response.text)
    except ValueError as exc:
        return _result(check.type, False, f"Invalid JSON: {exc}")

    validator = validator_for(check.schema)
    try:
        validator.check_schema(check.schema)
        # An empty registry permits local references without fetching remote schemas.
        validator(check.schema, registry=Registry()).validate(data)
    except SchemaError as exc:
        return _result(check.type, False, f"Invalid schema: {exc.message}")
    except Unresolvable as exc:
        return _result(check.type, False, f"Unresolved schema reference: {exc}")
    except ValidationError as exc:
        return _result(check.type, False, f"{exc.json_path}: {exc.message}")
    return _result(check.type, True, "")


def check_regex(check: RegexCheck, response: CompletionResponse) -> CheckResult:
    try:
        matches = re.search(check.pattern, response.text) is not None
    except re.error as exc:
        return _result(check.type, False, f"Invalid regex: {exc}")
    expectation = "match" if check.must_match else "avoid"
    return _result(
        check.type, matches == check.must_match, f"Expected to {expectation} {check.pattern!r}"
    )


def check_contains(check: ContainsCheck, response: CompletionResponse) -> CheckResult:
    needle, text = check.value, response.text
    if not check.case_sensitive:
        needle, text = needle.casefold(), text.casefold()
    expectation = "contain" if check.must_contain else "omit"
    return _result(
        check.type,
        (needle in text) == check.must_contain,
        f"Expected to {expectation} {check.value!r}",
    )


def _subset(expected: object, actual: object) -> bool:
    """Allow extra object keys at any depth. Arrays retain their length and order."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _subset(value, actual[key]) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_subset(a, b) for a, b in zip(expected, actual, strict=True))
        )
    # JSON booleans and numbers are distinct even though True == 1 in Python.
    return isinstance(expected, bool) == isinstance(actual, bool) and expected == actual


def check_tool_call(check: ToolCallCheck, response: CompletionResponse) -> CheckResult:
    found = any(
        call.name == check.name and _subset(check.arguments_subset, call.arguments)
        for call in response.tool_calls
    )
    return _result(check.type, found, f"No call to {check.name!r} with the expected arguments")


def check_latency_budget(check: LatencyBudgetCheck, response: CompletionResponse) -> CheckResult:
    return _result(
        check.type,
        response.latency_ms <= check.max_ms,
        f"Latency {response.latency_ms:g} ms exceeds {check.max_ms:g} ms",
    )


def check_token_budget(check: TokenBudgetCheck, response: CompletionResponse) -> CheckResult:
    usage = response.usage
    failures = [
        f"{label} tokens {count} exceed {limit}"
        for label, count, limit in [
            ("Output", usage.output_tokens, check.max_output_tokens),
            ("Total", usage.total_tokens, check.max_total_tokens),
        ]
        if limit is not None and count > limit
    ]
    return _result(check.type, not failures, ". ".join(failures))
