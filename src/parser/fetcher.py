"""
Завантаження сторінок каталогу САЗ через Playwright з сесією, збереженою після ручного входу.

Playwright імпортується лише всередині `PlaywrightFetcher`, тому тести й CI його не потребують. Запити йдуть
через `context.request` (cookies сесії, без рендеру JS). Логіка повторів винесена в `fetch_with_retry`.

Використання ШІ: персональне атомарне збереження, шифрування сесії та бюджет часу додано Codex. Перевірка: pytest.
Файл створено за допомогою Claude (Claude Code). Перевірка: tests/test_saz_fetcher.py
(на підставних відповідях, без мережі).
Codex уточнив класифікацію повторів запиту. Перевірка: тести ін'єкції збоїв без браузера.
"""

import contextlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Protocol, Tuple
from urllib.parse import urlencode, urljoin, urlsplit

from cryptography.fernet import Fernet, InvalidToken

from . import session_store
from .config import SazSettings

logger = logging.getLogger(__name__)
_state_lock = threading.Lock()

# (HTTP-статус, фінальний URL після редиректів, текст відповіді)
RawResponse = Tuple[int, str, str]


class SessionExpired(Exception):
    """Сесія САЗ відсутня або протухла: потрібен новий ручний вхід (scripts/saz_login.py)."""


class FetchError(Exception):
    """Сторінку не вдалося завантажити після всіх повторів."""


class TransientFetchError(Exception):
    """Тимчасовий збій одного запиту (тайм-аут, обрив з'єднання): його можна повторити."""


def _is_transient_request_error(error: Exception) -> bool:
    if isinstance(error, (TimeoutError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
        return True
    try:
        from playwright.sync_api import Error
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    except ModuleNotFoundError as exc:
        if exc.name != "playwright":
            raise
        return False
    if isinstance(error, PlaywrightTimeoutError):
        return True
    # APIRequestContext reports Node socket errors in the first line.
    return isinstance(error, Error) and bool(
        re.search(r"\b(?:ECONNRESET|ETIMEDOUT|EPIPE|EAI_AGAIN)\b", str(error).partition("\n")[0])
    )


class PageFetcher(Protocol):
    def fetch(self, page: int) -> str: ...


def catalog_url(settings: SazSettings, page: int) -> str:
    query = urlencode(
        [
            ("filter[academic_year][]", settings.academic_year),
            ("filter[level][]", settings.level),
            ("page", page),
        ]
    )
    return f"{settings.base_url}/course/catalog?{query}"


def looks_like_login(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.path.rstrip("/") == "/auth/login" or parsed.hostname == "login.microsoftonline.com"


def fetch_with_retry(
    get: Callable[[], RawResponse],
    *,
    retries: int,
    delay_s: float,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """
    429, 5xx і тимчасові збої (тайм-аут, обрив) повторюємо з наростаючою паузою; кількість спроб обмежена
    (`retries + 1`), після останньої — `FetchError`. Редирект на логін означає протухлу сесію.
    """
    last_error = "невідома помилка"
    for attempt in range(retries + 1):
        try:
            status, url, body = get()
        except TransientFetchError as exc:
            last_error = str(exc)
            if attempt < retries:
                sleep(delay_s * (2**attempt))
            continue
        if status in (401, 403) or looks_like_login(url):
            raise SessionExpired("SAZ_SESSION_EXPIRED: виконайте scripts/saz_login.py")
        if status == 200:
            if "/auth/login" in body and re.search(r"<input\b[^>]*\btype\s*=\s*['\"]?password\b", body, re.I):
                raise SessionExpired("SAZ_SESSION_EXPIRED: виконайте scripts/saz_login.py")
            return body
        last_error = f"HTTP {status}"
        if status != 429 and status < 500:
            break
        if attempt < retries:
            sleep(delay_s * (2**attempt))
    raise FetchError(f"Не вдалося завантажити сторінку: {last_error}")


def start_with_retry(
    start: Callable[[], None],
    *,
    retries: int = 2,
    delay_s: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    cleanup: Callable[[], None] = lambda: None,
) -> None:
    """
    Запуск драйвера Playwright і браузера іноді падає («Connection closed while reading from the driver»),
    найчастіше коли системі не вистачає пам'яті. Повторюємо з паузою, а після невдачі даємо зрозуміле повідомлення.
    """
    last = "невідома помилка"
    for attempt in range(retries + 1):
        try:
            return start()
        except Exception as exc:  # Playwright кидає різні типи винятків
            last = type(exc).__name__
            cleanup()
            if attempt < retries:
                sleep(delay_s * (attempt + 1))
    raise FetchError(
        f"Не вдалося запустити браузер Playwright ({last}). Перевірте вільну пам'ять і виконайте "
        "`playwright install chromium`, потім повторіть запуск."
    )


def save_session_state(context, settings: SazSettings) -> None:
    persist_session_cookies(context.storage_state()["cookies"], settings)


def persist_session_cookies(cookies, settings: SazSettings, previous: Optional[bytes] = None) -> None:
    """Save only SAZ cookies. A worker must preserve a newer login saved during its scan."""
    data = _encode_session(cookies, settings)
    if settings.owner_id is not None:
        session_store.write(settings.owner_id, data, previous)
        return
    with _state_lock:
        path = settings.state_path
        if previous is not None and (not path.is_file() or path.read_bytes() != previous):
            return
        _write_session_file(path, data)


def session_connected(settings: SazSettings) -> bool:
    try:
        _decode_session(_read_session(settings), settings)
    except (FileNotFoundError, ValueError, TypeError, KeyError, InvalidToken):
        return False
    return True


def clear_session_state(settings: SazSettings) -> None:
    if settings.owner_id is not None:
        session_store.clear(settings.owner_id)
        return
    with _state_lock:
        settings.state_path.unlink(missing_ok=True)


def _read_session(settings: SazSettings) -> bytes:
    if settings.owner_id is None:
        return settings.state_path.read_bytes()
    data = session_store.read(settings.owner_id)
    if data is None:
        raise FileNotFoundError
    return data


def _decode_session(data: bytes, settings: SazSettings) -> dict:
    if settings.session_key:
        data = Fernet(settings.session_key.encode("ascii")).decrypt(data)
    elif settings.owner_id is not None:
        raise ValueError("Для персональної сесії потрібен ключ шифрування")
    state = json.loads(data)
    if not isinstance(state, dict) or state.get("owner_id") != settings.owner_id:
        raise ValueError("Невірний власник сесії САЗ")
    cookies = state.get("cookies")
    if not isinstance(cookies, list) or not cookies:
        raise ValueError("Порожня сесія САЗ")
    return {"cookies": cookies, "origins": state.get("origins", [])}


def _encode_session(browser_cookies, settings: SazSettings) -> bytes:
    host = urlsplit(settings.base_url).hostname or ""
    cookies = []
    for cookie in browser_cookies:
        domain = cookie["domain"].lstrip(".").lower()
        if domain and (domain == host or ("." in domain and host.endswith("." + domain))):
            cookies.append(cookie)
    if not cookies:
        raise FetchError("САЗ не надав cookies для повторного входу")
    state = {"cookies": cookies, "origins": []}
    if settings.owner_id is not None:
        if not settings.session_key:
            raise ValueError("Для персональної сесії потрібен ключ шифрування")
        state["owner_id"] = settings.owner_id
    data = json.dumps(state).encode("utf-8")
    if settings.session_key:
        return Fernet(settings.session_key.encode("ascii")).encrypt(data)
    return data


def _write_session_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as temp:
            temporary = Path(temp.name)
            temp.write(data)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_catalog_response(request, url: str, timeout_ms: float) -> RawResponse:
    # Використання ШІ: Codex поєднав класифікацію з #259 із безпечними редиректами.
    # Перевірка: тести ін’єкції збоїв і сканування.
    try:
        response = request.get(url, timeout=timeout_ms, max_redirects=0)
    except Exception as exc:
        message = f"{type(exc).__name__} під час запиту до САЗ"
        if _is_transient_request_error(exc):
            raise TransientFetchError(message) from None
        raise FetchError(message) from None
    try:
        status = response.status
        if 300 <= status < 400:
            target = response.headers.get("location", "")
            return status, urljoin(url, target), ""
        return status, response.url, response.text() if status == 200 and not looks_like_login(response.url) else ""
    except Exception as exc:
        raise FetchError(f"{type(exc).__name__} під час читання відповіді САЗ") from None
    finally:
        with contextlib.suppress(Exception):
            response.dispose()


class PlaywrightFetcher:
    def __init__(self, settings: SazSettings):
        self._settings = settings
        self._playwright = None
        self._browser = None
        self._context = None
        self._last_request_at: Optional[float] = None
        self._deadline: Optional[float] = None
        self._state = None
        self._state_bytes: Optional[bytes] = None

    def __enter__(self) -> "PlaywrightFetcher":
        try:
            self._state_bytes = _read_session(self._settings)
            self._state = _decode_session(self._state_bytes, self._settings)
        except (FileNotFoundError, ValueError, TypeError, KeyError, InvalidToken) as exc:
            raise SessionExpired("SAZ_SESSION_EXPIRED: оновіть сесію через scripts/saz_login.py") from exc
        except OSError:
            raise FetchError("Не вдалося прочитати файл сесії САЗ") from None
        start_with_retry(self._start, delay_s=self._settings.delay_s * 2, cleanup=self._stop)
        return self

    def _start(self) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=True, chromium_sandbox=bool(self._settings.session_key)
        )
        self._context = self._browser.new_context(storage_state=self._state)
        # Глобальний тайм-аут контексту (на випадок викликів без явного `timeout`)
        self._context.set_default_timeout(self._settings.timeout_s * 1000)

    def _stop(self) -> None:
        """Закриває те, що встигло запуститись; помилки закриття ігноруємо."""
        for resource in (self._context, self._browser):
            if resource is not None:
                with contextlib.suppress(Exception):
                    resource.close()
        if self._playwright is not None:
            with contextlib.suppress(Exception):
                self._playwright.stop()
        self._context = self._browser = self._playwright = None

    def set_deadline(self, deadline: float) -> None:
        self._deadline = deadline

    def _remaining(self) -> float:
        if self._deadline is None:
            return self._settings.timeout_s
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise FetchError("Перевищено ліміт часу обходу каталогу")
        return remaining

    def _sleep(self, seconds: float) -> None:
        if self._deadline is not None and seconds >= self._remaining():
            raise FetchError("Перевищено ліміт часу обходу каталогу")
        time.sleep(seconds)

    def __exit__(self, exc_type, *_exc) -> None:
        try:
            if exc_type is None and self._context is not None:
                try:
                    persist_session_cookies(self._context.storage_state()["cookies"], self._settings, self._state_bytes)
                except Exception as exc:
                    logger.warning("Не вдалося оновити сесію САЗ: %s", type(exc).__name__)
        finally:
            self._stop()

    def _pause(self) -> None:
        if self._last_request_at is not None:
            wait = self._settings.delay_s - (time.monotonic() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = time.monotonic()

    def fetch(self, page: int) -> str:
        url = catalog_url(self._settings, page)

        def get() -> RawResponse:
            self._pause()
            timeout_ms = min(self._settings.timeout_s, self._remaining()) * 1000
            return read_catalog_response(self._context.request, url, timeout_ms)

        return fetch_with_retry(
            get, retries=self._settings.max_retries, delay_s=self._settings.delay_s, sleep=self._sleep
        )
