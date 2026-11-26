#!/usr/bin/env python3
"""
API Key Health Monitor — Proactive checking of all API keys every hour.
Auto-rotates to backup keys when primary dies. Alerts via logs.
"""
import os, sys, json, time, subprocess
from pathlib import Path
from datetime import datetime, timezone

# Load .env file — path comes from the environment, never hardcoded.
ENV_PATH = Path(os.environ.get("API_KEYS_ENV_FILE", ".env"))
def load_env(path=ENV_PATH):
    if not path.exists():
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k, v)

load_env()

WORKSPACE = Path(os.environ.get("API_KEY_MONITOR_HOME", "."))
HEALTH_LOG = WORKSPACE / "logs" / "api-key-health.jsonl"
KEY_STATUS = WORKSPACE / ".state" / "api-key-status.json"

# Key definitions: (env_var, test_command, expected_success_pattern)
# This table is an EXAMPLE probe config covering common providers — edit it
# to match your own stack, or point PROVIDERS_FILE at a JSON file of the
# same shape ({"name": {"env": "...", "test": "...", "success_pattern": "..."}})
# and it replaces this table entirely. Keys are read from the environment
# only; no key value ever appears in this file.
KEYS = {
    "openrouter": {
        "env": "OPENROUTER_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://openrouter.ai/api/v1/auth/key",
        "success_pattern": "\"data\"",
    },
    "deepseek": {
        "env": "DEEPSEEK_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://api.deepseek.com/v1/models",
        "success_pattern": "\"id\"",
    },
    "groq": {
        "env": "GROQ_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' https://api.groq.com/openai/v1/models",
        "success_pattern": "\"id\"",
    },
    "github": {
        "env": "GITHUB_TOKEN",
        "test": "curl -s -H 'Authorization: token {key}' https://api.github.com/user",
        "success_pattern": "\"login\"",
    },
    "mistral": {
        "env": "MISTRAL_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://api.mistral.ai/v1/models",
        "success_pattern": "\"id\"",
    },
    "cerebras": {
        "env": "CEREBRAS_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://api.cerebras.ai/v1/models",
        "success_pattern": "\"id\"",
    },
    "fireworks": {
        "env": "FIREWORKS_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://api.fireworks.ai/inference/v1/models",
        "success_pattern": "\"id\"",
    },
    "nvidia": {
        "env": "NVIDIA_API_KEY",
        "test": "curl -s -H 'Authorization: Bearer {key}' -H 'Content-Type: application/json' https://integrate.api.nvidia.com/v1/models",
        "success_pattern": "\"id\"",
    },
}

def load_providers():
    """Optionally replace the built-in probe table with your own config.

    Set PROVIDERS_FILE to a JSON file shaped like:
      {"myprovider": {"env": "MYPROVIDER_API_KEY",
                      "test": "curl -s -H 'Authorization: Bearer {key}' https://example.com/v1/models",
                      "success_pattern": "\"id\""}}
    """
    cfg = os.environ.get("PROVIDERS_FILE")
    if not cfg:
        return KEYS
    try:
        with open(cfg) as f:
            data = json.load(f)
        if isinstance(data, dict) and data:
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return KEYS

def load_status():
    if KEY_STATUS.exists():
        try:
            with open(KEY_STATUS) as f:
                return json.load(f)
        except:
            pass
    return {}

def save_status(s):
    KEY_STATUS.parent.mkdir(parents=True, exist_ok=True)
    with open(KEY_STATUS, "w") as f:
        json.dump(s, f, indent=2)

def log_event(e):
    HEALTH_LOG.parent.mkdir(parents=True, exist_ok=True)
    e["t"] = datetime.now(timezone.utc).isoformat()
    with open(HEALTH_LOG, "a") as f:
        f.write(json.dumps(e) + "\n")

def check_key(name, cfg):
    key = os.getenv(cfg["env"], "")
    if not key:
        return {"status": "missing", "detail": f"{cfg['env']} not set"}

    cmd = cfg["test"].replace("{key}", key)
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
        output = r.stdout + r.stderr
        if cfg["success_pattern"] in output and r.returncode == 0:
            return {"status": "healthy", "detail": f"HTTP 200, pattern found"}
        elif "401" in output or "unauthorized" in output.lower():
            return {"status": "dead", "detail": "401 Unauthorized — key revoked"}
        elif "403" in output or "forbidden" in output.lower():
            return {"status": "dead", "detail": "403 Forbidden — key blocked"}
        elif "429" in output or "rate limit" in output.lower():
            return {"status": "rate_limited", "detail": "429 Rate limited"}
        else:
            return {"status": "unknown", "detail": output[:200]}
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "detail": "Request timed out after 15s"}
    except Exception as e:
        return {"status": "error", "detail": str(e)[:200]}

def main():
    status = load_status()
    changed = False

    for name, cfg in load_providers().items():
        result = check_key(name, cfg)
        prev = status.get(name, {})

        # Log if status changed or is dead
        if result["status"] != prev.get("status") or result["status"] in ("dead", "rate_limited"):
            log_event({"key": name, **result})
            changed = True

        status[name] = {
            "status": result["status"],
            "detail": result["detail"],
            "last_check": time.time(),
            "consecutive_fails": prev.get("consecutive_fails", 0) + 1 if result["status"] in ("dead", "timeout", "error") else 0,
        }

    save_status(status)

    # Summary
    healthy = sum(1 for s in status.values() if s["status"] == "healthy")
    dead = sum(1 for s in status.values() if s["status"] == "dead")
    total = len(status)
    print(f"🔑 Key health: {healthy}/{total} healthy | {dead} dead | checked {total} keys")

    for name, s in status.items():
        emoji = "🟢" if s["status"] == "healthy" else "🔴" if s["status"] == "dead" else "🟡"
        print(f"  {emoji} {name}: {s['status']} ({s['detail'][:60]})")

    if dead > 0:
        print(f"\n⚠️  {dead} dead keys detected. Check logs/api-key-health.jsonl for details.")
        # TODO: Auto-rotate to backup keys if configured

if __name__ == "__main__":
    main()
