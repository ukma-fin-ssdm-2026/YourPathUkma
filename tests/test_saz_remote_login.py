"""Використання ШІ: тести віддаленого входу, шифрування та розмежування сесій додано Codex. Перевірка: pytest."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet

from src.api.routes.admin import saz_session
from src.parser import session_store, sync
from src.parser.config import load_settings
from src.parser.fetcher import PlaywrightFetcher, SessionExpired, clear_session_state, persist_session_cookies
from src.parser.remote_login import Login, LoginNotFound, LoginPending, RemoteLogin, login_host

ROOT = "/api/v1/admin/saz-session"
SAZ_HOST = "my.ukma.edu.ua"
COOKIE = {"name": "saz-test", "value": "synthetic-cookie-value", "domain": SAZ_HOST}


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setenv("SAZ_AUTORUN", "1")
    monkeypatch.setenv("SAZ_REMOTE_LOGIN", "1")
    monkeypatch.setenv("SAZ_STATE_PATH", str(tmp_path / "saz.enc"))
    monkeypatch.setenv("SAZ_SESSION_KEY", Fernet.generate_key().decode("ascii"))
    return load_settings()


def test_session_is_encrypted_and_stale_refresh_preserves_new_login(settings, monkeypatch):
    persist_session_cookies([COOKIE, {**COOKIE, "domain": "login.microsoftonline.com"}], settings)
    previous = settings.state_path.read_bytes()
    assert b"synthetic-cookie-value" not in previous
    assert b"microsoftonline" not in Fernet(settings.session_key).decrypt(previous)

    monkeypatch.setattr(PlaywrightFetcher, "_start", lambda _: None)
    fetcher = PlaywrightFetcher(settings)
    assert fetcher.__enter__()._state["cookies"] == [COOKIE]

    updated = {**COOKIE, "value": "new-session"}
    persist_session_cookies([updated], settings)
    current = settings.state_path.read_bytes()
    persist_session_cookies([COOKIE], settings, previous)
    assert settings.state_path.read_bytes() == current
    clear_session_state(settings)
    persist_session_cookies([COOKIE], settings, current)
    assert not settings.state_path.exists()


def test_admin_starts_and_completes_remote_login(admin_client, settings, monkeypatch):
    start = AsyncMock(return_value="test-login-id")

    async def complete(owner, login_id):
        assert (owner, login_id) == (1, "test-login-id")
        persist_session_cookies([COOKIE], load_settings(owner_id=owner))

    monkeypatch.setattr(saz_session.remote_login, "start", start)
    monkeypatch.setattr(saz_session.remote_login, "complete", complete)
    assert admin_client.get(ROOT).json() == {"connected": False}
    blocked = admin_client.post("/api/v1/admin/sync-jobs", json={"source": "saz_catalog"})
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "SAZ_SESSION_REQUIRED"

    created = admin_client.post(ROOT + "/login")
    assert created.status_code == 201 and created.json() == {"id": "test-login-id"}
    start.assert_awaited_once_with(1, load_settings(owner_id=1))
    assert admin_client.post(ROOT + "/login/test-login-id/complete").status_code == 204
    assert admin_client.get(ROOT).json() == {"connected": True}
    assert admin_client.delete(ROOT).status_code == 204
    assert admin_client.get(ROOT).json() == {"connected": False}


def test_remote_input_cannot_leak_invalid_text_in_errors(admin_client, settings, monkeypatch):
    command = AsyncMock()
    monkeypatch.setattr(saz_session.remote_login, "input", command)
    path = ROOT + "/login/test-id/input"
    response = admin_client.post(path, json={"host": SAZ_HOST, "action": {"kind": "key", "key": "secret-text"}})
    assert response.status_code == 422
    assert "secret-text" not in response.text
    command.assert_not_called()


def test_only_the_owner_can_view_or_control_the_approved_origin(settings):
    async def check():
        manager = RemoteLogin()
        page = SimpleNamespace(
            url="https://login.microsoftonline.com/example",
            is_closed=lambda: False,
            screenshot=AsyncMock(return_value=b"frame"),
            keyboard=SimpleNamespace(insert_text=AsyncMock()),
        )
        manager._logins[1] = Login("id", 1, settings, None, None, SimpleNamespace(pages=[page]))
        with pytest.raises(LoginNotFound):
            await manager.frame(2, "id")
        assert await manager.frame(1, "id") == (b"frame", "login.microsoftonline.com")

        with pytest.raises(LoginPending):
            await manager.input(1, "id", SAZ_HOST, SimpleNamespace(kind="text", text="example"))
        page.keyboard.insert_text.assert_not_called()
        assert not login_host("https://login.microsoftonline.com.evil.example")

    asyncio.run(check())


def test_browser_saves_only_a_verified_catalog(settings):
    async def check():
        manager = RemoteLogin()
        response = SimpleNamespace(
            status=302,
            url="https://my.ukma.edu.ua/course/catalog",
            text=AsyncMock(return_value='<div class="summary">1–20 із <b>100</b></div>'),
            dispose=AsyncMock(),
        )
        context = SimpleNamespace(
            request=SimpleNamespace(get=AsyncMock(return_value=response)),
            storage_state=AsyncMock(return_value={"cookies": [COOKIE]}),
        )
        driver = SimpleNamespace(stop=AsyncMock())
        browser = SimpleNamespace(close=AsyncMock())
        manager._logins[1] = Login("id", 1, settings, driver, browser, context)

        with pytest.raises(LoginPending):
            await manager.complete(1, "id")
        assert not settings.state_path.exists()
        context.storage_state.assert_not_called()

        response.status = 200
        response.text.return_value = '<div class="summary"><b>1–20</b> із <b>100</b></div>'
        await manager.complete(1, "id")
        assert settings.state_path.is_file()
        browser.close.assert_awaited_once()
        driver.stop.assert_awaited_once()
        with pytest.raises(LoginNotFound):
            await manager.frame(1, "id")

    asyncio.run(check())


def test_other_admin_cannot_use_or_disconnect_my_saz_session(admin_client, settings, monkeypatch):
    from src.api.common import get_current_student_id
    from src.api.main import app
    from src.db import enums as db_enums
    from src.db.models.users import User
    from src.db.session import session_factory

    opened = {}

    async def start(owner, owner_settings):
        opened[owner] = owner_settings
        return "browser"

    async def complete(owner, _login_id):
        persist_session_cookies([{**COOKIE, "value": f"test-cookie-{owner}"}], opened[owner])

    monkeypatch.setattr(saz_session.remote_login, "start", start)
    monkeypatch.setattr(saz_session.remote_login, "complete", complete)
    monkeypatch.setattr("src.api.routes.admin.sync.run_sync_job", lambda _job_id: None)
    with session_factory()() as db:
        other_admin = db.get(User, 42)
        original_role = other_admin.role
        other_admin.role = db_enums.UserRole.ADMIN
        db.commit()
    try:
        assert admin_client.post(ROOT + "/login").status_code == 201
        assert admin_client.post(ROOT + "/login/owner/complete").status_code == 204
        assert admin_client.get(ROOT).json() == {"connected": True}
        app.dependency_overrides[get_current_student_id] = lambda: 42
        assert admin_client.get(ROOT).json() == {"connected": False}
        blocked = admin_client.post("/api/v1/admin/sync-jobs", json={"source": "saz_catalog"})
        assert blocked.status_code == 409
        assert blocked.json()["code"] == "SAZ_SESSION_REQUIRED"
        assert admin_client.post(ROOT + "/login").status_code == 201
        assert admin_client.post(ROOT + "/login/other/complete").status_code == 204
        first = session_store.read(1)
        second = session_store.read(42)
        assert first and second and first != second
        assert b"test-cookie-1" not in first
        assert b"test-cookie-42" not in second
        assert b"test-cookie-1" in Fernet(settings.session_key).decrypt(first)
        assert b"test-cookie-42" in Fernet(settings.session_key).decrypt(second)
        assert not settings.state_path.exists()
        persist_session_cookies([COOKIE], opened[42], second)
        renewed = session_store.read(42)
        assert renewed != second
        persist_session_cookies([COOKIE], opened[42], second)
        assert session_store.read(42) == renewed
        assert admin_client.get(ROOT).json() == {"connected": True}
        assert admin_client.delete(ROOT).status_code == 204
        persist_session_cookies([COOKIE], opened[42], renewed)
        assert admin_client.get(ROOT).json() == {"connected": False}
        app.dependency_overrides[get_current_student_id] = lambda: 1
        assert admin_client.get(ROOT).json() == {"connected": True}

        def fake_fetcher(owner_settings):
            assert owner_settings.owner_id == 1
            raise SessionExpired("synthetic expired session")

        monkeypatch.setattr(sync, "PlaywrightFetcher", fake_fetcher)
        job = admin_client.post("/api/v1/admin/sync-jobs", json={"source": "saz_catalog"})
        assert job.status_code == 202
        sync.run_sync_job(job.json()["id"])
        result = admin_client.get(f'/api/v1/admin/sync-jobs/{job.json()["id"]}').json()
        assert result["error_message"].startswith("SAZ_SESSION_EXPIRED")
        assert admin_client.delete(ROOT).status_code == 204
    finally:
        app.dependency_overrides[get_current_student_id] = lambda: 1
        with session_factory()() as db:
            db.get(User, 42).role = original_role
            db.commit()


def test_admins_can_log_in_at_the_same_time_up_to_the_limit(settings, monkeypatch):
    from src.parser import remote_login as module

    async def check():
        manager = RemoteLogin()
        launched = []

        async def launch(owner, _settings):
            launched.append(owner)
            manager._logins[owner] = Login(f"id{owner}", owner, settings, None, None, None)
            return f"id{owner}"

        monkeypatch.setattr(manager, "_launch", launch)
        monkeypatch.setattr(module, "MAX_LOGINS", 2)
        assert await manager.start(1, settings) == "id1"
        assert await manager.start(2, settings) == "id2"
        with pytest.raises(module.LoginBusy):
            await manager.start(1, settings)
        with pytest.raises(module.LoginBusy):
            await manager.start(3, settings)
        manager._logins.pop(1)
        assert await manager.start(3, settings) == "id3"
        assert launched == [1, 2, 3]

    asyncio.run(check())
