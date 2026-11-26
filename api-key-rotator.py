#!/usr/bin/env python3
"""
API Key Rotator — Auto-detect dead keys and switch consumers to a working provider.

Probes each configured provider with its env-held key, records the first
working one in a small state file, and (optionally) runs your ROTATE_HOOK
command when the active provider changes, so your services can pick the new
provider up however they need to.
"""
import os, json, subprocess
from datetime import datetime, timezone
from pathlib import Path
import requests

STATE_FILE = Path(os.environ.get("ACTIVE_PROVIDER_STATE", ".state/active-provider.json"))

def check_provider(name, url, model, key_env):
    key = os.getenv(key_env)
    if not key:
        return False
    try:
        r = requests.post(
            f"{url}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 5},
            timeout=15
        )
        return r.status_code == 200
    except:
        return False

def get_working_provider():
    # Priority-ordered fallback list: (name, base URL, model, key env var).
    # Edit to match your own providers — keys are read from the environment.
    providers = [
        ("openrouter", "https://openrouter.ai/api/v1", "deepseek/deepseek-chat", "OPENROUTER_API_KEY"),
        ("groq", "https://api.groq.com/openai/v1", "llama-3.1-8b-instant", "GROQ_API_KEY"),
        ("cerebras", "https://api.cerebras.ai/v1", "llama3.1-8b", "CEREBRAS_API_KEY"),
        ("mistral", "https://api.mistral.ai/v1", "mistral-small-latest", "MISTRAL_API_KEY"),
        ("fireworks", "https://api.fireworks.ai/inference/v1", "accounts/fireworks/models/llama-v3p1-8b-instruct", "FIREWORKS_API_KEY"),
    ]
    
    for name, url, model, key_env in providers:
        if check_provider(name, url, model, key_env):
            return name, model
    
    return None, None

def apply_rotation(provider, model):
    """Notify consumers that the active provider changed.

    Set ROTATE_HOOK to a command of yours (e.g. a restart script); it is run
    with the new provider and model appended as arguments. With no hook set,
    the state file alone is the signal — consumers can poll it.
    """
    hook = os.environ.get("ROTATE_HOOK", "")
    if hook:
        subprocess.run([*hook.split(), provider, model], capture_output=True, timeout=30)
        print(f"  🔄 Ran rotation hook for {provider}")
    else:
        print(f"  🔄 Active provider is now {provider} (state file updated; no ROTATE_HOOK set)")

def main():
    print(f"🔑 API KEY ROTATOR — {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)
    
    provider, model = get_working_provider()

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    if not provider:
        print("🔴 NO WORKING PROVIDERS — dependent services will stall")
        # Save to state
        with open(STATE_FILE, "w") as f:
            json.dump({"provider": "none", "model": "none", "timestamp": datetime.now(timezone.utc).isoformat()}, f)
        return

    print(f"✅ Working: {provider} → {model}")

    # Check current state
    current = None
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            current = json.load(f).get("provider")

    if current != provider:
        print(f"  🔄 Rotating from {current} → {provider}")
        apply_rotation(provider, model)
    else:
        print(f"  ✅ Already using {provider}")

    # Save state
    with open(STATE_FILE, "w") as f:
        json.dump({
            "provider": provider,
            "model": model,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }, f)

if __name__ == "__main__":
    main()
