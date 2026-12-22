# api-key-liveness-checker

Hourly liveness checker for a stack of provider API keys: probe each key,
mark the dead ones, and rotate to a backup provider **before** your agent
discovers the outage mid-task.

Dead API keys are the #1 silent killer of unattended agents. A key that was
fine yesterday gets revoked, expires, or runs out of credit, and the first
symptom is a failed task at 3am. This checks liveness on a schedule instead.

> Not to be confused with a presence check: tools that only verify a key
> *exists and looks formatted right* can't tell you it's dead. This one
> actually calls the provider.

## Files

- `api-key-health-monitor.py` — probes every configured key, tracks status
  and consecutive failures, logs changes.
- `api-key-rotator.py` — finds the first working provider from a
  priority-ordered fallback list, records it as active, and notifies your
  services when it changes.
- `.env.example` — the env vars involved. Keys live in the environment only;
  nothing is hardcoded.
- `providers.example.json` — example of a custom probe config (see below).

## How the monitor works

For each provider it runs a small probe command (usually a `curl` to a cheap
authenticated endpoint like `/models`), and classifies the result:

- `healthy` — success pattern found in the output
- `dead` — 401/403 (revoked or blocked)
- `rate_limited` — 429
- `missing` — env var not set
- `timeout` / `error` / `unknown` — anything else, with the raw detail kept

State is kept in `.state/api-key-status.json` (including a
`consecutive_fails` counter), and status *changes* — plus every dead or
rate-limited result — are appended to `logs/api-key-health.jsonl`. Run it
hourly from cron:

```cron
7 * * * * cd /path/to/api-key-liveness-checker && python3 api-key-health-monitor.py
```

## How the rotator works

`api-key-rotator.py` walks its fallback list in order, probes each provider
with a minimal chat completion, and writes the first working
`{provider, model}` pair to `.state/active-provider.json`. If the active
provider changed, it also runs your `ROTATE_HOOK` command (if set) with the
new provider and model as arguments — point it at whatever restarts or
reconfigures your services. With no hook, consumers can simply poll the
state file.

## Configuration

| Env var | Default | Purpose |
| --- | --- | --- |
| `API_KEYS_ENV_FILE` | `.env` | File the monitor loads keys from |
| `API_KEY_MONITOR_HOME` | `.` | Root for `logs/` and `.state/` |
| `PROVIDERS_FILE` | — | JSON probe config replacing the built-in table |
| `ACTIVE_PROVIDER_STATE` | `.state/active-provider.json` | Rotator state file |
| `ROTATE_HOOK` | — | Command run on provider change |

The built-in probe table covers OpenRouter, DeepSeek, Groq, GitHub, Mistral,
Cerebras, Fireworks, and NVIDIA as *examples* — edit `KEYS` in the monitor,
or ship your own table via `PROVIDERS_FILE`:

```json
{"myprovider": {"env": "MYPROVIDER_API_KEY",
                "test": "curl -s -H 'Authorization: Bearer {key}' https://api.example.com/v1/models",
                "success_pattern": "\"id\""}}
```

`{key}` in a test command is replaced with the env value at probe time.

## Limits

- Probes are only as good as the endpoint you pick: a `/models` call proves
  the key authenticates, not that your specific model/quota works. The
  rotator's chat-completion probe is stronger but spends a few tokens.
- A 429 is reported as `rate_limited`, not `dead` — don't rotate away from a
  key that's merely throttled unless your own policy says to.
- Rotation changes *which provider is marked active*; making your services
  honour that is your hook's job.
- The monitor shells out to `curl`; test commands from a `PROVIDERS_FILE`
  you didn't write are shell commands — treat the file as trusted config.

## License

MIT — see `LICENSE`.

---
<!-- manteclaw-funnel -->
**More from Manteclaw:** free MCP server with 100 tools (no API key) — add `https://manteclaw-mcp-lite.fly.dev/mcp` to your MCP client. Paid per-call x402 APIs (signed receipts, five chains): https://manteclaw-x402.fly.dev/ · Offline dev-tool bundles: [Signatures, Hashes & Encoding Toolkit](https://payhip.com/b/jqvT4) and more at https://payhip.com/Manteclaw
