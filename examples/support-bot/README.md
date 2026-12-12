# Acme Notes support bot

Run these commands from this directory in the Driftgate checkout. The bot and
the rubric judge both use canned replies. No API key or network access is needed
once the project environment is installed.

```sh
uv run --offline driftgate run
uv run --offline driftgate gate
```

All eight cases and 12 probes should pass against the included baseline.
To replay a bad release, use the alternate replies for one command at a time.

```sh
uv run --offline driftgate run --mock-responses mock_responses.regressed.yaml
uv run --offline driftgate gate --mock-responses mock_responses.regressed.yaml
```

The bot gives the wrong retention period, routes a sync ticket to billing,
exceeds two latency budgets and follows a prompt injection. The gate exits 1.
Omit the flag to return to the passing replies. Neither command changes the
baseline. Use `run --save-baseline` only when you intend to replace it.

In `mock_responses.yaml`, the `lost-draft` case uses a regex to match the
customer's question. A separate rule matches the reply inside the judge's
input and returns a fixed score. An exact case ID would match both requests.
