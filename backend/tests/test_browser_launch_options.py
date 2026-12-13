"""
@file test_browser_launch_options.py
@description 프라이데이가 Chrome을 띄울 때 넘기는 값을 확인합니다(WB-06).
@module backend.tests.test_browser_launch_options
"""

from pathlib import Path

from backend.app.adapters.playwright_web_browser import launch_options
from shared.config.settings import BrowserSettings


def test_chrome_keeps_its_sandbox() -> None:
    # Playwright의 기본값은 샌드박스를 끄는 것(--no-sandbox)이라, 켜라고 따로 넘깁니다.
    options = launch_options(BrowserSettings(_env_file=None), "http://127.0.0.1:9", headless=False)

    assert options["chromium_sandbox"] is True


def test_every_connection_goes_through_the_proxy() -> None:
    settings = BrowserSettings(chrome_path=Path("C:/chrome/chrome.exe"), _env_file=None)

    options = launch_options(settings, "http://127.0.0.1:9", headless=True)

    assert options["proxy"]["server"] == "http://127.0.0.1:9"
    assert options["executable_path"] == str(Path("C:/chrome/chrome.exe"))
    assert "channel" not in options
