"""Read JSON responses shared by schema checks and rubric grading."""

import json
import re
from typing import Never


def _invalid_constant(value: str) -> Never:
    raise ValueError(f"{value} is not a JSON number")


def parse_json(text: str) -> object:
    """Accept bare JSON or a single fenced JSON block."""
    text = text.strip()
    fence = re.fullmatch(r"```(?:json)?(.*)```", text, re.IGNORECASE | re.DOTALL)
    return json.loads(fence[1] if fence else text, parse_constant=_invalid_constant)
