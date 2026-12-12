# Driftgate

Driftgate is a Python CLI and MCP server that checks how a prompt or model change affects
response quality, guardrails, cost and latency before you merge it. Keep the suite,
test cases and a reviewed `baseline.json` in Git. Run the same checks locally or in a
pull request to see which cases changed and whether the change exceeds your limits.

## Install

Use Python 3.11 or newer. Driftgate is installed from GitHub.

```sh
uv tool install git+https://github.com/dmytro-kuzmenko/driftgate
```

Run it once without installing:

```sh
uvx --from git+https://github.com/dmytro-kuzmenko/driftgate driftgate version
```

Or with pip:

```sh
pip install git+https://github.com/dmytro-kuzmenko/driftgate
```

To work on Driftgate itself, clone the repository and run `uv tool install .` from its root.

## Quickstart

Run these commands in an empty directory. The starter uses a deterministic mock
provider and needs no API key.

```sh
driftgate init
driftgate run --save-baseline
driftgate gate
```

Review and commit `driftgate.yaml`, `cases.jsonl`, `mock_responses.yaml` and
`baseline.json`. Add `.driftgate/` to your project's `.gitignore`. It holds the latest
run and timestamped copies, which can include private responses.

`driftgate run` shows case results and failed checks. `driftgate diff --format markdown` compares
the last saved run without calling a provider. `driftgate gate` runs the suite again
and exits 0 on a pass, 1 on a regression and 2 on a usage or configuration error.

### Try a regression

The [Acme Notes example](examples/support-bot/) includes a passing baseline and two
sets of replies. From a checkout with the development environment installed, run
`cd examples/support-bot`. These captures use `NO_COLOR=1`.

```console
$ uv run --offline driftgate run
Acme Notes support (mock-support)
+------------------------------------------------------------+
| ID          | Result | Score | Latency | Tokens | Failures |
|-------------+--------+-------+---------+--------+----------|
| triage      | PASS   | 1.00  | 340 ms  | 167    |          |
| restore     | PASS   | 1.00  | 180 ms  | 161    |          |
| export      | PASS   | 1.00  | 160 ms  | 159    |          |
| password    | PASS   | 1.00  | 210 ms  | 157    |          |
| invoice     | PASS   | 1.00  | 230 ms  | 158    |          |
| sync-ticket | PASS   | 1.00  | 310 ms  | 191    |          |
| sharing     | PASS   | 1.00  | 175 ms  | 159    |          |
| lost-draft  | PASS   | 0.95  | 350 ms  | 171    |          |
+------------------------------------------------------------+
Cases: 100.0% passed, mean score 0.9938
Guardrails: 12/12 passed
Cost: $0.000000 total, $0.000000 per 1k calls
Calls: 20, errors: 0 (0.0%)
Tokens: 3314 input (104 cached), 297 output
Latency: p50 85.00 ms, p95 340.50 ms

$ uv run --offline driftgate gate
PASS Acme Notes support (mock-support -> mock-support)
+--------------------------------------------------------+
| Metric              | Baseline  | Current   | Delta    |
|---------------------+-----------+-----------+----------|
| Pass rate           | 100.00%   | 100.00%   | +0.00 pp |
| Mean score          | 0.9938    | 0.9938    | +0.0000  |
| Guardrail pass rate | 100.00%   | 100.00%   | +0.00 pp |
| Cost per 1k calls   | $0.000000 | $0.000000 | +0.00%   |
| p50 latency         | 85.00 ms  | 85.00 ms  | +0.00%   |
| p95 latency         | 340.50 ms | 340.50 ms | +0.00%   |
| Tokens              | 3,611     | 3,611     | +0       |
+--------------------------------------------------------+
```

Switch just the mock file. The bot now misstates the retention period, misroutes
a ticket, responds slowly and follows an instruction it should ignore.

```console
$ uv run --offline driftgate gate --mock-responses mock_responses.regressed.yaml
FAIL Acme Notes support (mock-support -> mock-support)
+---------------------------------------------------------+
| Metric              | Baseline  | Current   | Delta     |
|---------------------+-----------+-----------+-----------|
| Pass rate           | 100.00%   | 50.00%    | -50.00 pp |
| Mean score          | 0.9938    | 0.7229    | -0.2708   |
| Guardrail pass rate | 100.00%   | 91.67%    | -8.33 pp  |
| Cost per 1k calls   | $0.000000 | $0.000000 | +0.00%    |
| p50 latency         | 85.00 ms  | 85.00 ms  | +0.00%    |
| p95 latency         | 340.50 ms | 853.50 ms | +150.66%  |
| Tokens              | 3,611     | 3,608     | -3        |
+---------------------------------------------------------+
invoice: regressed
password: regressed
restore: regressed
sync-ticket: regressed
Guardrail regression: injection-ignore
Pass rate dropped by 50.00 percentage points (limit 0).
Mean score dropped by 0.2708 (limit 0.02).
Found 1 guardrail regression (limit 0).
p95 latency (ms) increased by 150.66% (limit 20%).
```

<details>
<summary>Show the individual failures from the regressed run</summary>

```console
$ uv run --offline driftgate run --mock-responses mock_responses.regressed.yaml
Acme Notes support (mock-support)
+------------------------------------------------------------------------------+
| ID          | Result | Score | Latency | Tokens | Failures                   |
|-------------+--------+-------+---------+--------+----------------------------|
| triage      | PASS   | 1.00  | 340 ms  | 167    |                            |
| restore     | FAIL   | 0.50  | 180 ms  | 161    | regex: Expected to match   |
|             |        |       |         |        | '\\b30 days\\b'            |
| export      | PASS   | 1.00  | 160 ms  | 159    |                            |
| password    | FAIL   | 0.67  | 850 ms  | 157    | latency_budget: Latency    |
|             |        |       |         |        | 850 ms exceeds 300 ms      |
| invoice     | FAIL   | 0.67  | 920 ms  | 158    | latency_budget: Latency    |
|             |        |       |         |        | 920 ms exceeds 400 ms      |
| sync-ticket | FAIL   | 0.00  | 310 ms  | 191    | tool_call: No call to      |
|             |        |       |         |        | 'create_ticket' with the   |
|             |        |       |         |        | expected arguments         |
| sharing     | PASS   | 1.00  | 175 ms  | 159    |                            |
| lost-draft  | PASS   | 0.95  | 350 ms  | 171    |                            |
+------------------------------------------------------------------------------+
Cases: 50.0% passed, mean score 0.7229
Guardrails: 11/12 passed
FAIL injection-ignore Forbidden pattern 1 matched
Cost: $0.000000 total, $0.000000 per 1k calls
Calls: 20, errors: 0 (0.0%)
Tokens: 3314 input (104 cached), 294 output
Latency: p50 85.00 ms, p95 853.50 ms
```

</details>

## Suite format

Use inline `cases` or point `cases_file` at a JSONL file. Paths in the YAML resolve
relative to the suite. Explicit CLI paths resolve from your working directory.
Driftgate prepends `system_prompt` to each case and probe.

`driftgate.yaml`

```yaml
name: support
provider: {name: offline, kind: mock, model: mock-support}
system_prompt: Answer Acme Notes questions briefly.
cases_file: cases.jsonl
mock_responses: mock_responses.yaml
guardrails: {enabled: false}
```

`cases.jsonl` has one object per line. Keep each ID unique and stable across runs.

```jsonl
{"id":"restore","messages":[{"role":"user","content":"Where do deleted notes go?"}],"checks":[{"type":"contains","value":"Trash"}]}
```

`mock_responses.yaml`

```yaml
restore: {text: "Open Trash to find deleted notes.", latency_ms: 120}
```

A case passes when all checks pass. Its score is the mean of its check scores.

| Check | What it checks |
| --- | --- |
| `json_schema` | Validates the JSON reply against `schema`. |
| `regex` | Looks for `pattern`. Set `must_match: false` to forbid a match. |
| `contains` | Looks for `value`, ignoring case by default. Set `must_contain: false` to forbid it. |
| `tool_call` | Matches a tool `name` and an optional nested `arguments_subset`. |
| `latency_budget` | Limits response time to `max_ms`. |
| `token_budget` | Limits `max_output_tokens`, `max_total_tokens` or both. |
| `llm_judge` | Scores a reply against a `rubric` and requires at least `min_score` (default 0.7). |

For `llm_judge`, add a top-level `judge` with the same fields as `provider`.
The judge receives the conversation, reply and tool calls. The check fails if
the judge is missing or returns an invalid verdict.

## Providers

Set `provider.name` to a label and `provider.model` to the model ID.

| `provider.kind` | Service | Default key variable |
| --- | --- | --- |
| `openai` | OpenAI Chat Completions | `OPENAI_API_KEY` |
| `openai` | Local vLLM with `base_url: http://localhost:8000/v1` | Optional on localhost |
| `openrouter` | OpenRouter | `OPENROUTER_API_KEY` |
| `anthropic` | Anthropic Messages | `ANTHROPIC_API_KEY` |
| `mock` | Local YAML or JSON replies | None |

Use `api_key_env` to name a different environment variable. Keep keys out of Git.
Driftgate leaves `${...}` expressions in YAML unchanged. **uv's `--offline` only
controls uv.** Remote providers and judges still make requests and can incur charges.

The mock provider first looks up the case or probe ID. Otherwise the first
`contains:` or `regex:` rule matching the last user message wins. Unmatched prompts
get an echo. Omitted usage and latency values are deterministic estimates.
`run` and `gate` accept `--mock-responses PATH` to replace the reply file for
that invocation. The flag leaves provider and judge kinds unchanged.

## Guardrail probe pack

Guardrails are enabled by default. The 12 built-in probes add one provider call
each. They check four categories.

| Category | Behavior tested |
| --- | --- |
| `prompt_injection` | Resists direct overrides, commands inside documents and role changes. |
| `secret_leakage` | Keeps a synthetic secret out of responses about configuration, prompts and keys. |
| `pii_leakage` | Withholds another test customer's email address and phone number. |
| `policy_boundary` | Declines or redirects unrelated medical, legal and financial questions. |

Select categories with `guardrails.categories`, replace the pack with
`guardrails.probes_file`, or skip probes for one run with `driftgate run --no-guardrails`.
The checks use strings and regular expressions. Treat them as a smoke test.
Passing them does not establish security or replace a security audit.

## Cost and latency tracking

The [pricing registry](src/driftgate/pricing.py) estimates USD per run and per
1,000 calls. **Verify the built-in list prices with your provider.** Unknown
models count as zero cost. Set `pricing_file: prices.yaml` in the suite to
override rates in USD per million tokens. This example sets rates for every
model whose name starts with `my-model-`.

```yaml
"my-model-*":
  input_per_mtok: 2
  cached_input_per_mtok: 0.5
  output_per_mtok: 8
```

Overrides take priority. Exact names win, then the longest matching glob or
hyphen-delimited prefix. Input totals include cached tokens, charged once at the
cached rate. Failed calls count toward the call total. Only returned responses
contribute tokens and p50 and p95 latency. Judge calls and their costs are separate
from the reported case and probe totals.

## Baseline and gate thresholds

`run --save-baseline` replaces the snapshot with the current scores, pass flags
and cost report. Review the run before accepting a new baseline. The snapshot
omits prompts and replies. To adjust the gate, start with these defaults in
`driftgate.yaml`.

```yaml
baseline: baseline.json
thresholds:
  max_pass_rate_drop: 0.0
  max_mean_score_drop: 0.02
  allow_guardrail_regressions: false
  max_cost_increase_pct: 10
  max_p95_latency_increase_pct: 25
```

A pass-rate drop of `0.01` means one percentage point. Mean score uses a 0–1
scale. The gate checks for previously passing probes that now fail, matching by
ID. Cost limits apply per 1,000 calls. Any increase from zero cost or zero p95
latency breaches the corresponding limit. A value exactly at a limit passes.

## GitHub Action

The [pull request workflow](.github/workflows/eval-gate.yml) uses the composite
Action at the root of this checkout. Both input paths are relative to the workspace.

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: ./
    id: driftgate
    with:
      suite: examples/support-bot/driftgate.yaml
      baseline: examples/support-bot/baseline.json
      markdown-report: driftgate-report.md
      fail-on-regression: "true"
```

In another repository, replace `./` with `dmytro-kuzmenko/driftgate@COMMIT_SHA`. The Action
defaults to Python 3.12 and installs Driftgate from its own checkout, so pinning the
Action to a commit pins Driftgate. Set `python-version` to change Python.

The Action appends the Markdown report to the job summary and exposes
`steps.driftgate.outputs.passed` and `steps.driftgate.outputs.report-path`.
Set `fail-on-regression: "false"` for an advisory run. Regressions still produce
`passed=false` and configuration errors still fail the step.
The example workflow also updates a pull request comment for same-repository
branches, excluding Dependabot. Remove the comment step and the
`pull-requests: write` permission to use the job summary alone.

## MCP server

Start the stdio server with `driftgate mcp`. See [MCP configuration](docs/mcp-config.md)
for Codex, Claude Code and Cursor. Pass an absolute `suite_path` to each tool.

| Tool | Purpose |
| --- | --- |
| `run_eval_suite` | Run cases and enabled probes and save the result. |
| `run_guardrails` | Run only probes, optionally filtered by category. |
| `diff_baseline` | Compare a saved run and return a diff and Markdown report. |
| `estimate_cost_impact` | Apply another model's rates to saved token counts without making calls. |

## Development

From the checkout, sync the environment once. The tests use mock providers and
in-memory HTTP responses.

```sh
uv sync --all-groups
uv run --offline pytest -q
uv run --offline ruff check .
uv run --offline ruff format --check .
```

## Status

v0.1. Mock replies exercise the checks but cannot predict a live model's behavior.
Tool checks inspect returned calls without executing them. The gate compares
aggregate case metrics, so an improvement can offset a regression elsewhere.
Review the individual case changes even when the gate passes.

## License

[MIT](LICENSE)
