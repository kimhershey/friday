"""
@file test_web_address_guard.py
@description 웹 도구의 주소 문지기가 PC 내부 주소와 사설 대역을 막는지 확인합니다.
@module backend.tests.test_web_address_guard
"""

import ipaddress

import pytest

from backend.app.ports.web_browser import WebBlockedError, WebHostNotFoundError
from backend.app.services.web_address_guard import (
    IpAddress,
    WebAddressGuard,
    normalize_internal_host,
)

_HOSTS: dict[str, tuple[str, ...]] = {
    "example.com": ("93.184.215.14",),
    "router.home": ("192.168.0.1",),
    "mixed.test": ("93.184.215.14", "10.0.0.5"),
    "v6.test": ("2606:2800:21f:cb07:6820:80da:af6b:8b2c",),
}


async def _resolve(host: str) -> tuple[IpAddress, ...]:
    return tuple(ipaddress.ip_address(address) for address in _HOSTS.get(host, ()))


def _guard(*allowed: str) -> WebAddressGuard:
    return WebAddressGuard(allowed_internal_hosts=allowed, resolver=_resolve)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/news?id=1",
        "http://example.com:8080/",
        "https://v6.test/",
        "https://8.8.8.8/",
        # 이름을 찾지 못한 주소는 여기서 막지 않습니다. 브라우저가 열지 못하고 알려 줍니다.
        "https://no-such-host.test/",
    ],
)
async def test_public_addresses_pass(url: str) -> None:
    await _guard().check(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8101/v1/models",
        "http://[::1]/",
        "http://10.1.2.3/",
        "http://172.16.0.9/",
        "http://192.168.0.1/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/",
        "http://[::ffff:192.168.0.1]/",
        "http://[fe80::1]/",
        "http://router.home/",
        # 주소 가운데 하나라도 내부면 막습니다.
        "https://mixed.test/",
    ],
)
async def test_internal_addresses_are_blocked(url: str) -> None:
    with pytest.raises(WebBlockedError):
        await _guard().check(url)


@pytest.mark.parametrize(
    "url",
    ["file:///C:/Users/me/secret.txt", "ftp://example.com/", "javascript:alert(1)", "example.com"],
)
async def test_only_http_and_https_pass(url: str) -> None:
    with pytest.raises(WebBlockedError):
        await _guard().check(url)


async def test_address_without_a_host_is_blocked() -> None:
    with pytest.raises(WebBlockedError):
        await _guard().check("https:///path")


async def test_allowed_internal_hosts_pass() -> None:
    guard = _guard("router.home", "192.168.0.20")

    await guard.check("http://router.home/status")
    await guard.check("http://192.168.0.20:8123/")
    # 허용하지 않은 내부 주소는 그대로 막습니다.
    with pytest.raises(WebBlockedError):
        await guard.check("http://192.168.0.21/")


async def test_localhost_name_is_blocked_with_the_real_resolver() -> None:
    guard = WebAddressGuard(allowed_internal_hosts=())

    with pytest.raises(WebBlockedError):
        await guard.check("http://localhost:3000/")


async def test_connection_goes_to_the_checked_address() -> None:
    guard = _guard("router.home")

    assert await guard.connect_address("example.com") == "93.184.215.14"
    assert await guard.connect_address("8.8.8.8") == "8.8.8.8"
    # 허용한 내부 주소는 이름 그대로 접속합니다.
    assert await guard.connect_address("Router.Home") == "router.home"


@pytest.mark.parametrize("host", ["127.0.0.1", "mixed.test", "::1", "192.168.0.1"])
async def test_connection_to_internal_addresses_is_blocked(host: str) -> None:
    with pytest.raises(WebBlockedError):
        await _guard().connect_address(host)


async def test_connection_to_an_unknown_name_is_not_found() -> None:
    with pytest.raises(WebHostNotFoundError):
        await _guard().connect_address("no-such-host.test")


async def test_hosts_added_in_the_settings_window_pass_until_they_are_taken_out() -> None:
    guard = _guard("router.home")

    guard.set_added_hosts(["192.168.0.20"])
    await guard.check("http://192.168.0.20:8123/")
    assert await guard.connect_address("192.168.0.20") == "192.168.0.20"

    guard.set_added_hosts([])
    with pytest.raises(WebBlockedError):
        await guard.check("http://192.168.0.20:8123/")
    # 환경변수로 허용한 주소는 그대로입니다.
    await guard.check("http://router.home/status")
    assert guard.fixed_hosts == ("router.home",)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("router.home", "router.home"),
        ("  NAS.Local ", "nas.local"),
        ("192.168.0.20", "192.168.0.20"),
        ("localhost", "localhost"),
        ("FE80::1", "fe80::1"),
        ("my-printer", "my-printer"),
    ],
)
def test_a_host_name_or_an_address_is_tidied(text: str, expected: str) -> None:
    assert normalize_internal_host(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "http://router.home",
        "router.home:8080",
        "router.home/admin",
        "[fe80::1]",
        "-bad.home",
        "bad-.home",
        "two words",
        "a..b",
        "*.home",
        "192.168.0.0/24",
        "x" * 254,
    ],
)
def test_anything_but_a_host_name_or_an_address_is_refused(text: str) -> None:
    assert normalize_internal_host(text) is None
