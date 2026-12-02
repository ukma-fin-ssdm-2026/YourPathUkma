"""AI feature availability and safe defaults.

Використання ШІ: Codex додав перевірку конфігурації AI; перевірка: pytest.
"""

import os
from urllib.parse import urlsplit


def generation_available() -> bool:
    if os.getenv("AI_ENABLED", "0") != "1" or os.getenv("AI_AUTORUN", "0") != "1":
        return False
    if not os.getenv("LLM_API_KEY", "").strip() or not os.getenv("LLM_MODEL", "gemini-2.0-flash").strip():
        return False
    try:
        url = urlsplit(os.getenv("LLM_API_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"))
        timeout = int(os.getenv("LLM_TIMEOUT_SECONDS", "300"))
        _ = url.port
        return (
            url.scheme == "https"
            and bool(url.hostname)
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment
            and 0 < timeout <= 300
        )
    except ValueError:
        return False
