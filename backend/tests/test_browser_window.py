"""
@file test_browser_window.py
@description 사용자가 직접 로그인하도록 프라이데이 Chrome 프로필의 로그인 창을 띄우는 진입점과 그 창의 동작을 확인합니다(WB-06).
@module backend.tests.test_browser_window
"""

from collections.abc import Iterator, Sequence
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from backend.app.adapters.playwright_operated_browser import (
    SIGN_IN_OPEN,
    PlaywrightOperatedBrowser,
)
from backend.app.adapters.sign_in_chrome import installed_chrome
from backend.app.core.app import create_app
from backend.app.ports.web_browser import WebBrowserUnavailableError
from backend.tests.conftest import build_test_settings
from backend.tests.web_fakes import FakeOperatedBrowser


@pytest.fixture
def operated() -> FakeOperatedBrowser:
    return FakeOperatedBrowser()


@pytest.fixture
def browser_client(operated: FakeOperatedBrowser) -> Iterator[TestClient]:
    with TestClient(create_app(build_test_settings(), operated_browser=operated)) as client:
        yield client


def test_sign_in_window_is_opened(
    browser_client: TestClient, operated: FakeOperatedBrowser, web_headers: dict[str, str]
) -> None:
    response = browser_client.post("/browser/window", headers=web_headers)

    assert response.status_code == 204
    assert operated.actions == [("sign_in",)]


def test_only_the_web_server_can_show_it(
    browser_client: TestClient, operated: FakeOperatedBrowser, agent_headers: dict[str, str]
) -> None:
    response = browser_client.post("/browser/window", headers=agent_headers)

    assert response.status_code == 401
    assert operated.actions == []


def test_chrome_that_does_not_start_is_reported(
    browser_client: TestClient, operated: FakeOperatedBrowser, web_headers: dict[str, str]
) -> None:
    operated.sign_in_error = WebBrowserUnavailableError("Chrome을 찾지 못했습니다.")

    response = browser_client.post("/browser/window", headers=web_headers)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "browser_unavailable"


# ── 로그인 창 ────────────────────────────────────────────


class _Chrome:
    """띄운 Chrome 프로세스 흉내. 사용자가 창을 닫으면 끝납니다."""

    def __init__(self) -> None:
        self.returncode: int | None = None


class _Spawner:
    def __init__(self) -> None:
        self.commands: list[Sequence[str]] = []
        self.processes: list[_Chrome] = []

    async def __call__(self, command: Sequence[str]) -> _Chrome:
        self.commands.append(command)
        process = _Chrome()
        self.processes.append(process)
        return process


@pytest.fixture
def spawner() -> _Spawner:
    return _Spawner()


@pytest.fixture
def operator(tmp_path: Path, spawner: _Spawner) -> PlaywrightOperatedBrowser:
    settings = build_test_settings().browser
    return PlaywrightOperatedBrowser(
        settings,
        MagicMock(),
        tmp_path / "profile",
        spawn=spawner,
        find_chrome=lambda _settings: Path("C:/Chrome/chrome.exe"),
    )


async def test_sign_in_chrome_is_plain_and_uses_fridays_profile(
    operator: PlaywrightOperatedBrowser, spawner: _Spawner, tmp_path: Path
) -> None:
    await operator.open_sign_in()

    (command,) = spawner.commands
    assert command[0] == str(Path("C:/Chrome/chrome.exe"))
    assert f"--user-data-dir={tmp_path / 'profile'}" in command
    # 원격 조작 통로와 자동화 표시가 없는 평범한 창입니다.
    assert not any("remote-debugging" in part or "automation" in part for part in command)


async def test_operating_waits_until_the_sign_in_window_is_closed(
    operator: PlaywrightOperatedBrowser, spawner: _Spawner
) -> None:
    await operator.open_sign_in()

    # 같은 프로필을 두 Chrome이 함께 쓸 수 없어, 로그인 창이 열린 동안에는 조작하지 않고 까닭을 알립니다.
    with pytest.raises(WebBrowserUnavailableError) as raised:
        await operator.open("https://example.com/")
    assert raised.value.args[0] == SIGN_IN_OPEN


async def test_second_request_keeps_watching_the_first_window(
    operator: PlaywrightOperatedBrowser, spawner: _Spawner
) -> None:
    await operator.open_sign_in()
    await operator.open_sign_in()
    # 두 번째 Chrome은 열려 있는 Chrome에 창을 넘기고 곧 끝납니다.
    spawner.processes[1].returncode = 0

    with pytest.raises(WebBrowserUnavailableError):
        await operator.open("https://example.com/")


async def test_missing_chrome_is_reported(tmp_path: Path, spawner: _Spawner) -> None:
    operator = PlaywrightOperatedBrowser(
        build_test_settings().browser,
        MagicMock(),
        tmp_path / "profile",
        spawn=spawner,
        find_chrome=lambda _settings: None,
    )

    with pytest.raises(WebBrowserUnavailableError):
        await operator.open_sign_in()
    assert spawner.commands == []


def test_installed_chrome_is_found_by_channel(tmp_path: Path) -> None:
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_bytes(b"")
    settings = build_test_settings().browser.model_copy(
        update={"chrome_path": None, "chrome_channel": "chrome"}
    )

    found = installed_chrome(
        settings, {"PROGRAMFILES": str(tmp_path / "none"), "LOCALAPPDATA": str(tmp_path)}
    )

    assert found == chrome
