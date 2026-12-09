"""
Egress policy — who we are allowed to talk to, and what we are allowed to say.

Default deny. A host not on this list cannot be reached, full stop, and the
attempt is journalled as a threat event. That single rule kills most of what
malicious scraped content could do (beaconing, exfil, pulling a second stage),
because the fetcher physically has nowhere to send it.

Two classes of host, and the distinction is load-bearing:
  CREDENTIALED  the four model APIs. These, and ONLY these, may receive an
                Authorization / x-api-key header.
  ANONYMOUS     the literature/data sources. A request to one of these is
                scanned for key material before it leaves; if a key appears in
                a URL, header or body, the request is blocked, not sanitized.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CREDENTIALED = "credentialed"
ANONYMOUS = "anonymous"


@dataclass(frozen=True)
class HostRule:
    host: str                       # exact host or ".suffix" for subdomains
    klass: str
    why: str
    key_env: str = ""               # secret name allowed to be sent here
    max_rps: float = 1.0            # our own politeness cap
    tags: tuple = field(default_factory=tuple)


# --- model providers ------------------------------------------------------- #
MODEL_HOSTS = [
    HostRule("api.anthropic.com", CREDENTIALED, "Claude — mathematical reasoning",
             "ANTHROPIC_API_KEY", 2.0, ("llm", "claude")),
    HostRule("api.mistral.ai", CREDENTIALED, "Mistral — cheap triage",
             "MISTRAL_API_KEY", 2.0, ("llm", "mistral")),
    HostRule("api.groq.com", CREDENTIALED, "Groq — fast/free triage",
             "GROQ_API_KEY", 2.0, ("llm", "groq")),
    HostRule("generativelanguage.googleapis.com", CREDENTIALED,
             "Gemini — vision + triage", "GEMINI_API_KEY", 2.0, ("llm", "gemini")),
    # round 3, item 9
    HostRule("api.openai.com", CREDENTIALED, "OpenAI", "OPENAI_API_KEY", 2.0,
             ("llm", "openai")),
    HostRule("api.deepseek.com", CREDENTIALED, "DeepSeek API", "DEEPSEEK_API_KEY", 2.0,
             ("llm", "deepseek")),
    HostRule("api.x.ai", CREDENTIALED, "xAI (Grok)", "XAI_API_KEY", 2.0, ("llm", "xai")),
    HostRule("openrouter.ai", CREDENTIALED, "OpenRouter", "OPENROUTER_API_KEY", 2.0,
             ("llm", "openrouter")),
    HostRule("api.together.xyz", CREDENTIALED, "Together AI", "TOGETHER_API_KEY", 2.0,
             ("llm", "together")),
    HostRule("api.fireworks.ai", CREDENTIALED, "Fireworks AI", "FIREWORKS_API_KEY", 2.0,
             ("llm", "fireworks")),
]

# --- sources of PSE RIMAN (all keyless) ------------------------------------ #
SOURCE_HOSTS = [
    HostRule("alpo.ge", ANONYMOUS, "Alpöge — the 14 archive parts and remark.pdf", "", 4.0,
             ("archive",)),
    HostRule("math.mit.edu", ANONYMOUS, "Sutherland (MIT) — published checks", "", 1.0,
             ("cited",)),
    HostRule("github.com", ANONYMOUS, "GitHub — leanprover-community mirror and notes",
             "", 2.0, ("cited", "mirror")),
    HostRule("raw.githubusercontent.com", ANONYMOUS, "GitHub — raw files (NOTES.md)",
             "", 2.0, ("cited",)),
    HostRule("huggingface.co", ANONYMOUS, "HuggingFace — GGUF models (on request)", "", 2.0,
             ("model",)),
    HostRule(".hf.co", ANONYMOUS, "HuggingFace CDN (redirect for GGUF)", "", 2.0,
             ("model",)),
]

ALL_RULES = MODEL_HOSTS + SOURCE_HOSTS
_BY_HOST = {r.host: r for r in ALL_RULES}


def rule_for(host: str):
    """Exact match, then '.suffix' subdomain match. Returns None = deny."""
    host = (host or "").lower().strip().rstrip(".")
    if host in _BY_HOST:
        return _BY_HOST[host]
    for r in ALL_RULES:
        if r.host.startswith(".") and (host.endswith(r.host) or host == r.host[1:]):
            return r
    return None


def is_allowed(host: str) -> bool:
    return rule_for(host) is not None


def is_credentialed(host: str) -> bool:
    r = rule_for(host)
    return bool(r and r.klass == CREDENTIALED)


def hosts_for_tag(tag: str) -> list[HostRule]:
    return [r for r in ALL_RULES if tag in r.tags]


def describe() -> list[dict]:
    """Table for the wizard's source screen (the static allowlist)."""
    return [{"host": r.host, "class": r.klass, "why": r.why,
             "key": r.key_env, "optional_key": bool(r.key_env) and r.klass == ANONYMOUS,
             "rps": r.max_rps, "tags": list(r.tags)}
            for r in ALL_RULES]
