# Copyright (c) 2026 OptimAIze.
"""Minimal OpenRouter chat client (stdlib only — no httpx/openai dependency).

Reads OPENROUTER_API_KEY / OPENROUTER_BASE_URL / OPENROUTER_MODEL from the
module's ``.env`` (or the process environment). Keeps the dependency surface at
zero: just ``urllib``. Handles 429/5xx with bounded retry + backoff, since the
free-tier model is frequently rate-limited upstream.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)


def _module_root() -> Path:
    # src/optimaize_work/agent/llm_client.py -> module root is parents[3]
    return Path(__file__).resolve().parents[3]


def load_dotenv(path: Path | None = None) -> dict[str, str]:
    """Tiny .env parser (KEY=VALUE, ignores comments/blank lines)."""
    env_path = path or (_module_root() / ".env")
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


class LLMConfigError(RuntimeError):
    """Raised when no API key is configured."""


class LLMUnavailable(RuntimeError):
    """Raised when the provider is unreachable / rate-limited after retries."""


class OpenRouterClient:
    """Chat-completions client for OpenRouter (or any OpenAI-compatible API)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        dotenv = load_dotenv()

        def pick(name: str, fallback: str = "") -> str:
            return os.getenv(name) or dotenv.get(name) or fallback

        self.api_key = api_key or pick("OPENROUTER_API_KEY")
        self.base_url = (base_url or pick("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")).rstrip("/")
        self.model = model or pick("OPENROUTER_MODEL", "openai/gpt-4o-mini")

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 2048,
        temperature: float = 0.3,
        max_retries: int = 4,
        timeout_s: float = 120.0,
    ) -> str:
        """Return the assistant message text for a chat-completions call."""
        if not self.is_configured():
            raise LLMConfigError(
                "No OPENROUTER_API_KEY configured (set it in modules/OptimAIze-Work/.env)."
            )

        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        ).encode("utf-8")

        last_err: Exception | None = None
        for attempt in range(max_retries):
            req = urllib.request.Request(
                self.base_url + "/chat/completions",
                data=body,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://optimaize.local/work",
                    "X-Title": "OptimAIze-Work",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    data = json.load(resp)
                    try:
                        return data["choices"][0]["message"]["content"]
                    except (KeyError, IndexError, TypeError) as exc:
                        detail = json.dumps(data, ensure_ascii=False)[:500]
                        raise LLMUnavailable(
                            f"LLM returned an invalid response body: {detail}"
                        ) from exc
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:200]
                last_err = exc
                if exc.code in (429, 500, 502, 503, 529):
                    wait = min(2 ** attempt * 2, 20)
                    logger.warning(
                        "LLM HTTP %s (attempt %d/%d), retrying in %ds: %s",
                        exc.code, attempt + 1, max_retries, wait, detail,
                    )
                    time.sleep(wait)
                    continue
                raise LLMUnavailable(f"LLM HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                last_err = exc
                wait = min(2 ** attempt * 2, 20)
                logger.warning("LLM transport error (attempt %d), retry in %ds: %s",
                               attempt + 1, wait, exc)
                time.sleep(wait)
        raise LLMUnavailable(f"LLM unreachable after {max_retries} attempts: {last_err}")
