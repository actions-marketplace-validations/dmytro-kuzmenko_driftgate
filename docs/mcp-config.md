# Driftgate MCP setup

Driftgate runs over stdio. Choose one configuration for your client.
Each one starts the server from GitHub with `uvx`, so install [uv](https://docs.astral.sh/uv/)
first. To pin a version, add `@COMMIT_SHA` or a tag after the repository URL.

If you already ran `uv tool install git+https://github.com/dmytro-kuzmenko/driftgate`, you can replace
`uvx --from git+https://github.com/dmytro-kuzmenko/driftgate driftgate mcp` with `driftgate mcp` in every example.

## Codex

Add this section to `~/.codex/config.toml`.

```toml
[mcp_servers.driftgate]
command = "uvx"
args = ["--from", "git+https://github.com/dmytro-kuzmenko/driftgate", "driftgate", "mcp"]
```

## Claude Code

Register the server from the command line.

```sh
claude mcp add driftgate -- uvx --from git+https://github.com/dmytro-kuzmenko/driftgate driftgate mcp
```

For project configuration, put this in `.mcp.json`.

```json
{
  "mcpServers": {
    "driftgate": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/dmytro-kuzmenko/driftgate", "driftgate", "mcp"]
    }
  }
}
```

## Cursor

Put this in `.cursor/mcp.json`.

```json
{
  "mcpServers": {
    "driftgate": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/dmytro-kuzmenko/driftgate", "driftgate", "mcp"]
    }
  }
}
```

## Running from a local checkout

To run a clone instead, install its environment with `uv sync` and replace
`/absolute/path/to/driftgate` with the directory containing `pyproject.toml`.

```toml
[mcp_servers.driftgate]
command = "uv"
args = ["run", "--directory", "/absolute/path/to/driftgate", "--offline", "--no-sync", "driftgate", "mcp"]
```

The same command and arguments work in `.mcp.json` and `.cursor/mcp.json`.

## Using the tools

Pass an absolute `suite_path` to each tool. The server may start in a different
directory from your project. Paths inside the YAML file resolve relative to
that file. Use absolute paths for explicit `run_path` and `baseline_path` overrides.

- `run_eval_suite` runs the cases and enabled probes. Set `include_guardrails`
  to `false` to skip probes.
- `run_guardrails` runs only probes. For example, set `categories` to
  `["pii_leakage"]` to check that category alone.
- `diff_baseline` compares a saved run to the baseline and returns the diff
  and a Markdown report.
- `estimate_cost_impact` uses recorded token counts and the candidate model's
  rates. It makes no provider calls. If the current cost is zero, the
  percentage change is undefined and the JSON delta is zero. Check the
  absolute costs and `candidate_price_unknown`.

Both run tools update `.driftgate/latest.json` beside the suite and keep a
timestamped copy in `.driftgate/runs/`. To compare a full evaluation after
a probes-only run, pass the earlier file as `run_path`.

Use trusted suites. Remote providers and judges can incur charges, even when
uv runs offline. Set any required API keys in the server environment and use
`api_key_env` to name the variable in the suite. Driftgate leaves expressions
such as `${OPENAI_API_KEY}` in YAML unchanged.
