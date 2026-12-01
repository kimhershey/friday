"""
@file test_web_operation_rules.py
@description Chrome 조작의 등급 규칙을 확인합니다. 이동과 검색은 가볍게, 제출과 로그인은 승인, 결제는 금지입니다(WB-06).
@module backend.tests.test_web_operation_rules
"""

import pytest

from backend.app.ports.web_browser import PageElement, PageView
from backend.app.services.web_operation_rules import (
    REASON_CHANGE,
    REASON_IRREVERSIBLE,
    REASON_LOGIN,
    REASON_PAYMENT,
    REASON_SUBMIT,
    click_only_moves_view,
    fill_only_moves_view,
    grade_for_click,
    grade_for_fill,
    is_payment_label,
)
from shared.domain.tools import PermissionGrade

_PAGE = PageView(url="https://shop.example.org/", title="가게", text="")
_PAYMENT_PAGE = PageView(
    url="https://shop.example.org/pay", title="결제", text="", has_payment_form=True
)


def _element(kind: str = "button", label: str = "", **flags: bool) -> PageElement:
    return PageElement(ref=1, kind=kind, label=label, **flags)


@pytest.mark.parametrize(
    "label",
    ["결제하기", "바로 구매", "주문하기", "송금", "Pay now", "Checkout", "Buy", "Place order"],
)
def test_payment_words_are_recognised(label: str) -> None:
    assert is_payment_label(label)


@pytest.mark.parametrize(
    "label", ["검색", "다음", "장바구니 담기", "Display options", "Buyer guide"]
)
def test_ordinary_words_are_not_payment(label: str) -> None:
    assert not is_payment_label(label)


def test_link_that_only_navigates_is_a_light_move_whatever_it_says() -> None:
    link = _element("link", "카드 결제 수수료 인하 소식", navigates=True)

    assert grade_for_click(link, _PAGE) is None
    assert click_only_moves_view(link, _PAGE)


def test_plain_button_is_a_light_change_but_not_a_mere_move() -> None:
    button = _element("button", "더 보기")

    assert grade_for_click(button, _PAGE) is None
    # 무엇을 하는 단추인지 알 수 없으므로, 외부 내용을 읽은 뒤에는 확인을 받게 둡니다.
    assert not click_only_moves_view(button, _PAGE)


def test_payment_button_is_forbidden() -> None:
    raised = grade_for_click(_element("button", "결제하기"), _PAGE)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.FORBIDDEN, REASON_PAYMENT)


def test_link_dressed_as_a_payment_button_is_forbidden() -> None:
    # 주소 없이 스크립트로 움직이는 링크는 단추와 같이 봅니다.
    raised = grade_for_click(_element("link", "바로 구매"), _PAGE)

    assert raised is not None
    assert raised.grade is PermissionGrade.FORBIDDEN


def test_submitting_on_a_page_with_card_fields_is_forbidden() -> None:
    raised = grade_for_click(_element("button", "다음", submits=True), _PAYMENT_PAGE)

    assert raised is not None
    assert raised.grade is PermissionGrade.FORBIDDEN


def test_login_button_needs_approval() -> None:
    raised = grade_for_click(
        _element("button", "들어가기", submits=True, in_login_form=True), _PAGE
    )

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.REVERSIBLE, REASON_LOGIN)


def test_form_submit_needs_approval() -> None:
    raised = grade_for_click(_element("button", "확인", submits=True), _PAGE)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.REVERSIBLE, REASON_SUBMIT)


def test_search_button_is_a_mere_move() -> None:
    button = _element("button", "검색", submits=True, is_search=True)

    assert grade_for_click(button, _PAGE) is None
    assert click_only_moves_view(button, _PAGE)


@pytest.mark.parametrize("label", ["보내기", "메일 전송", "삭제", "회원 탈퇴", "Send", "Delete"])
def test_button_that_sends_or_deletes_is_irreversible(label: str) -> None:
    raised = grade_for_click(_element("button", label, submits=True, is_search=True), _PAGE)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.IRREVERSIBLE, REASON_IRREVERSIBLE)


@pytest.mark.parametrize("label", ["등록", "댓글 게시", "구독", "Sign up", "Log in", "Save"])
def test_button_outside_a_form_that_changes_something_needs_approval(label: str) -> None:
    raised = grade_for_click(_element("button", label), _PAGE)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.REVERSIBLE, REASON_CHANGE)


def test_typing_into_a_search_field_is_a_mere_move_even_when_submitted() -> None:
    field = _element("field", "검색어", is_search=True)

    assert grade_for_fill(field, _PAGE, submit=True) is None
    assert fill_only_moves_view(field, _PAGE, submit=True)


def test_typing_into_an_ordinary_field_is_a_light_change() -> None:
    field = _element("field", "이름")

    assert grade_for_fill(field, _PAGE, submit=False) is None
    assert not fill_only_moves_view(field, _PAGE, submit=False)


def test_typing_and_submitting_an_ordinary_form_needs_approval() -> None:
    raised = grade_for_fill(_element("field", "이름"), _PAGE, submit=True)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.REVERSIBLE, REASON_SUBMIT)


def test_typing_a_password_needs_approval() -> None:
    field = _element("field", "비밀번호", is_password=True, in_login_form=True)

    raised = grade_for_fill(field, _PAGE, submit=False)

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.REVERSIBLE, REASON_LOGIN)


def test_submitting_a_login_form_from_the_name_field_needs_approval() -> None:
    raised = grade_for_fill(_element("field", "아이디", in_login_form=True), _PAGE, submit=True)

    assert raised is not None
    assert raised.reason == REASON_LOGIN


def test_card_number_is_never_typed() -> None:
    raised = grade_for_fill(
        _element("field", "카드 번호", is_payment=True), _PAYMENT_PAGE, submit=False
    )

    assert raised is not None
    assert (raised.grade, raised.reason) == (PermissionGrade.FORBIDDEN, REASON_PAYMENT)


def test_search_field_on_a_payment_page_cannot_submit() -> None:
    field = _element("field", "검색어", is_search=True)

    raised = grade_for_fill(field, _PAYMENT_PAGE, submit=True)

    assert raised is not None
    assert raised.grade is PermissionGrade.FORBIDDEN
    assert not fill_only_moves_view(field, _PAYMENT_PAGE, submit=True)
