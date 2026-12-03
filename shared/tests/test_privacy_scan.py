"""
@file test_privacy_scan.py
@description 개인정보 검사가 비밀 값, 계정 정보, 이메일, 전화번호, 주소, 등록한 문구를 찾아 가리는지 확인합니다(TR-12).
@module shared.tests.test_privacy_scan
"""

import pytest

from shared.logging.redaction import register_secret
from shared.privacy.scan import MASK_LABELS, MaskKind, PrivacyScanner, normalize_phrases


def _masked(text: str, *phrases: str) -> str:
    return PrivacyScanner(phrases).scan(text).text


def _kinds(text: str, *phrases: str) -> list[MaskKind]:
    result = PrivacyScanner(phrases).scan(text)
    return [segment.mask for segment in result.segments if segment.mask is not None]


@pytest.mark.parametrize(
    "text",
    [
        "연락처는 010-1234-5678",
        "01012345678로 전화해 줘",
        "+82 10-1234-5678 로 보내",
        "사무실은 02-555-1234 입니다",
        "031.123.4567",
    ],
)
def test_phone_numbers_are_masked(text: str) -> None:
    assert _kinds(text) == [MaskKind.PHONE]
    assert "1234" not in _masked(text)


@pytest.mark.parametrize(
    "text",
    [
        "받는 곳은 서울특별시 강남구 테헤란로 123 4동 501호로 해 줘",
        "성남시 분당구 판교역로 235",
        "경기도 수원시 팔달구 효원로 1",
        "부산시 해운대구 우동 1408-5번지",
    ],
)
def test_addresses_are_masked(text: str) -> None:
    assert _kinds(text) == [MaskKind.ADDRESS]


@pytest.mark.parametrize(
    "text",
    [
        "친구 집으로 3시에 가자",
        "다시 새로 2개 만들어 줘",
        "오늘은 2026-12-03 입니다",
        "회의는 3시 30분에 시작하고 12명이 옵니다",
        "버전 1.2.3으로 올려 줘",
        "아이디어 3개만 줘",
    ],
)
def test_ordinary_sentences_are_left_alone(text: str) -> None:
    result = PrivacyScanner().scan(text)

    assert result.mask_count == 0
    assert result.text == text


def test_email_addresses_are_masked() -> None:
    masked = _masked("메일은 someone.name+tag@example.co.kr 로 보내 줘")

    assert masked == f"메일은 {MASK_LABELS[MaskKind.EMAIL]} 로 보내 줘"


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ("비밀번호는 hunter2!x 야", "hunter2"),
        ("password=abc12345", "abc12345"),
        ('{"api_key": "k-123456789"}', "k-123456789"),
        ("Authorization: Bearer abcdefghijklmnop", "abcdefghijklmnop"),
        ("postgres://app:s3cretpw@db.internal/app", "s3cretpw"),
        ("토큰 ghp_abcdefghijklmnopqrstuvwxyz0123 써", "ghp_abcdefghijklmnop"),
        ("와이파이 암호: guest-2026", "guest-2026"),
    ],
)
def test_secrets_are_masked_but_their_names_stay(text: str, leaked: str) -> None:
    result = PrivacyScanner().scan(text)

    assert MaskKind.SECRET in [segment.mask for segment in result.segments]
    assert leaked not in result.text


def test_a_secret_this_program_registered_is_masked_as_is() -> None:
    register_secret("friday-web-token-for-scan-test")

    masked = _masked("헤더에 friday-web-token-for-scan-test 를 넣어")

    assert masked == f"헤더에 {MASK_LABELS[MaskKind.SECRET]} 를 넣어"


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ("주민번호 900101-1234567 입니다", "1234567"),
        ("카드 번호는 1234-5678-9012-3456", "5678"),
        ("계좌번호는 110-123-456789 로", "456789"),
        ("아이디: hershey97", "hershey97"),
        ("내 계정은 night_owl 이야", "night_owl"),
        ("login=admin01", "admin01"),
    ],
)
def test_account_details_are_masked(text: str, leaked: str) -> None:
    result = PrivacyScanner().scan(text)

    assert [segment.mask for segment in result.segments if segment.mask] == [MaskKind.ACCOUNT]
    assert leaked not in result.text


def test_registered_phrases_are_masked_whatever_the_case() -> None:
    masked = _masked("Project Aurora 일정과 project aurora 예산", "Project Aurora")

    label = MASK_LABELS[MaskKind.PHRASE]
    assert masked == f"{label} 일정과 {label} 예산"


def test_a_registered_phrase_wins_over_a_pattern_inside_it() -> None:
    kinds = _kinds("담당자 kim@example.com 에게", "담당자 kim@example.com")

    assert kinds == [MaskKind.PHRASE]


def test_counts_and_segments_describe_every_mask() -> None:
    result = PrivacyScanner().scan("010-1111-2222 과 a@b.kr 과 010-3333-4444")

    assert result.counts[MaskKind.PHONE] == 2
    assert result.counts[MaskKind.EMAIL] == 1
    assert result.counts[MaskKind.ADDRESS] == 0
    assert result.mask_count == 3
    assert [segment.text for segment in result.segments if segment.mask is None] == [" 과 ", " 과 "]


def test_an_empty_text_has_no_segments() -> None:
    result = PrivacyScanner().scan("")

    assert result.segments == ()
    assert result.text == ""


def test_stored_phrases_are_cleaned_when_read() -> None:
    stored = [" 오로라 ", "오로라", "x", 3, "가" * 201, "두 번째 문구"]

    assert normalize_phrases(stored) == ["오로라", "두 번째 문구"]
    assert normalize_phrases("오로라") == []
    assert len(normalize_phrases([f"문구 {index}" for index in range(150)])) == 100
