# Використання ШІ: Codex додав безпечні журнали спроб; перевірка: pytest.
# Використання ШІ: Codex обмежив спроби та прибрав тіла відповідей; перевірка: pytest.
"""
HTTP-клієнт до Gemini API у OpenAI-сумісному режимі (REL-001, PERF-001).

Конфігурується через змінні оточення:
    LLM_API_KEY         — API-ключ Gemini (обов'язково)
    LLM_API_BASE_URL    — base URL (default: https://generativelanguage.googleapis.com/v1beta/openai)
    LLM_MODEL           — модель (default: gemini-2.0-flash)
    LLM_TIMEOUT_SECONDS — таймаут запиту (default: 300, PERF-001: ≤5 хв)

Використання ШІ: файл створено за допомогою Antigravity (Claude Sonnet 4.6, Google DeepMind)
за requirements.md (REL-001: retry ≥2, PERF-001: ≤5 хв), AGENTS.md §5.
Перевірено: pytest tests/test_ai_worker.py (mock LLM), ruff check src/ai/llm_client.py.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time

import httpx

logger = logging.getLogger("yourpath.ai.llm_client")

_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
_DEFAULT_MODEL = "gemini-2.0-flash"
_DEFAULT_TIMEOUT = 300


class LLMError(Exception):
    """Помилка LLM після вичерпання всіх спроб."""

    def __init__(self, message: str, attempts: int, code: str = "AI_UNAVAILABLE") -> None:
        super().__init__(message)
        self.attempts = attempts
        self.code = code


def _get_config() -> dict:
    return {
        "api_key": os.environ.get("LLM_API_KEY", ""),
        "base_url": os.environ.get("LLM_API_BASE_URL", _DEFAULT_BASE_URL).rstrip("/"),
        "model": os.environ.get("LLM_MODEL", _DEFAULT_MODEL),
        "timeout": int(os.environ.get("LLM_TIMEOUT_SECONDS", _DEFAULT_TIMEOUT)),
    }


def _post_with_deadline(url: str, headers: dict, payload: dict, timeout: float):
    """Bound caller time even if a transport ignores its timeout."""
    result = queue.Queue(maxsize=1)

    def send():
        try:
            with httpx.Client(timeout=timeout) as client:
                result.put((True, client.post(url, headers=headers, json=payload)))
        except Exception as exc:
            result.put((False, exc))

    threading.Thread(target=send, daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty:
        raise httpx.TimeoutException("request timed out") from None
    if not ok:
        raise value
    return value


def generate(
    system_prompt: str, user_prompt: str, *, deadline: float | None = None, generation_id: int | None = None
) -> tuple[str, int]:
    """
    Відправляє промпт до Gemini (OpenAI-режим) і повертає (response_text, attempts_used).
    При тимчасових помилках — максимум дві повторні спроби.
    При вичерпанні — кидає LLMError.

    REL-001: мінімум 2 повторних спроби.
    PERF-001: таймаут ≤ 300 с.
    """
    cfg = _get_config()
    api_key = cfg["api_key"]
    base_url = cfg["base_url"]
    model = cfg["model"]
    timeout = cfg["timeout"]
    max_retries = 2  # REL-001: мінімум 2

    if not api_key:
        raise LLMError("LLM_API_KEY не задано", 0)

    url = f"{base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.3,
    }

    last_error: Exception | None = None
    attempts = 0
    deadline = deadline if deadline is not None else time.time() + 300

    for attempt in range(1, max_retries + 2):  # +2: 1 initial + max_retries retries
        remaining = deadline - time.time()
        if remaining <= 0:
            raise LLMError("Час генерації вичерпано", attempts, "AI_TIMEOUT")
        attempts = attempt
        retry_after = 0.0
        try:
            logger.info(
                json.dumps(
                    {"generation_id": generation_id, "stage": "llm_request", "attempt": attempt, "outcome": "started"}
                )
            )
            resp = _post_with_deadline(url, headers, payload, min(timeout, remaining))

            if time.time() >= deadline:
                raise LLMError("Час генерації вичерпано", attempts, "AI_TIMEOUT")
            if resp.status_code == 200:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                logger.info(
                    json.dumps(
                        {
                            "generation_id": generation_id,
                            "stage": "llm_request",
                            "attempt": attempt,
                            "outcome": "succeeded",
                        }
                    )
                )
                return content, attempts

            # Retryable server errors
            if resp.status_code >= 500:
                last_error = RuntimeError(f"HTTP {resp.status_code}")
                logger.warning("LLM server error attempt=%d status=%d", attempt, resp.status_code)
            elif resp.status_code == 429:
                last_error = RuntimeError("HTTP 429")
                logger.warning("LLM rate limited attempt=%d", attempt)
                try:
                    retry_after = max(0.0, float(resp.headers.get("Retry-After", 0)))
                except (ValueError, TypeError):
                    retry_after = 0.0
            else:
                # Non-retryable client error
                raise LLMError(f"HTTP {resp.status_code}", attempts)

        except httpx.TimeoutException:
            last_error = RuntimeError("timeout")
            logger.warning("LLM timeout attempt=%d", attempt)
        except httpx.RequestError:
            last_error = RuntimeError("network error")
            logger.warning("LLM network error attempt=%d", attempt)

        if attempt < max_retries + 1:
            remaining = deadline - time.time()
            wait = min(max(2**attempt, retry_after), 10.0, max(0.0, remaining))
            logger.info("Retrying in %.1fs", wait)
            time.sleep(wait)

    if time.time() >= deadline:
        raise LLMError("Час генерації вичерпано", attempts, "AI_TIMEOUT")
    raise LLMError(f"LLM недоступний після {attempts} спроб: {last_error}", attempts)
