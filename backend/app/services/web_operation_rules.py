"""
@file web_operation_rules.py
@description service 계층(SVC-BLT-09) — Chrome 조작의 등급 규칙입니다. 무엇을 누르고 어디에 넣는지에 따라 등급을 올립니다(WB-06).
@module backend.app.services.web_operation_rules

기본은 가벼운 변경(1등급)입니다. 양식 제출과 로그인은 되돌릴 수 있는 변경(2등급)으로 올려 승인을 받고,
보내거나 지우는 단추는 되돌릴 수 없는 변경(3등급)으로, 결제는 금지(4등급)로 올려 언제나 거부합니다.
링크 이동과 검색은 보는 화면을 옮길 뿐이라 올리지 않습니다.
"""

import re

from backend.app.ports.web_browser import PageElement, PageView
from backend.app.tools.base import GradeRaise
from shared.domain.tools import PermissionGrade

REASON_PAYMENT = "결제는 프라이데이가 대신 하지 않습니다."
REASON_LOGIN = "로그인 정보를 넣거나 로그인하는 동작입니다."
REASON_SUBMIT = "양식을 제출하는 동작입니다."
REASON_CHANGE = "사이트에 등록하거나 내용을 바꾸는 단추입니다."
REASON_IRREVERSIBLE = "보내거나 지우는 단추입니다. 누른 뒤에는 되돌릴 수 없을 수 있습니다."

# 결제를 뜻하는 단추의 글. 글 가운데에 들어 있으면 결제로 봅니다.
_PAYMENT_WORDS = re.compile(
    r"결제|구매|주문\s*하기|주문\s*완료|송금|이체|충전\s*하기"
    r"|\b(pay|payment|checkout|check out|buy|purchase|place order|order now|donate)\b",
    re.IGNORECASE,
)
# 보내거나 지우는 단추의 글.
_IRREVERSIBLE_WORDS = re.compile(
    r"보내기|전송|발송|삭제|지우기|탈퇴|\b(send|delete|remove|erase)\b", re.IGNORECASE
)
# 사이트에 무언가를 등록하거나 바꾸는 단추의 글.
_CHANGE_WORDS = re.compile(
    r"제출|등록|게시|올리기|저장|가입|신청|예약|구독|로그인|로그아웃"
    r"|\b(submit|post|publish|save|sign ?up|sign ?in|log ?in|log ?out|register|subscribe|apply|book)\b",
    re.IGNORECASE,
)


def _raise(grade: PermissionGrade, reason: str) -> GradeRaise:
    return GradeRaise(grade=grade, reason=reason)


def is_payment_label(label: str) -> bool:
    """
    단추의 글이 결제를 뜻하는지 봅니다.

    @param label: 화면에 보이는 글
    @returns: 결제, 구매, 주문, 송금을 뜻하면 True
    """
    return _PAYMENT_WORDS.search(label) is not None


def _grade_for_submit(element: PageElement) -> GradeRaise | None:
    """양식을 제출하는 동작의 등급을 정합니다. 결제 여부는 부르는 쪽이 먼저 봅니다."""
    if element.in_login_form:
        return _raise(PermissionGrade.REVERSIBLE, REASON_LOGIN)
    # 검색 양식의 제출은 페이지를 옮길 뿐 아무것도 바꾸지 않습니다.
    if element.is_search:
        return None
    return _raise(PermissionGrade.REVERSIBLE, REASON_SUBMIT)


def grade_for_click(element: PageElement, page: PageView) -> GradeRaise | None:
    """
    요소를 누르는 동작의 등급을 정합니다.

    @param element: 누를 요소
    @param page: 요소가 있는 페이지
    @returns: 올릴 등급과 까닭. 가벼운 변경으로 두면 None
    """
    # 다른 주소로 옮겨 가기만 하는 링크는 글이 무엇이든 이동입니다(기사 제목에 "결제"가 있어도 됩니다).
    if element.navigates:
        return None
    # 결제 단추이거나, 결제 정보를 넣는 페이지에서 제출하는 단추는 누르지 않습니다.
    if element.is_payment or is_payment_label(element.label):
        return _raise(PermissionGrade.FORBIDDEN, REASON_PAYMENT)
    if element.submits and page.has_payment_form:
        return _raise(PermissionGrade.FORBIDDEN, REASON_PAYMENT)
    if _IRREVERSIBLE_WORDS.search(element.label) is not None:
        return _raise(PermissionGrade.IRREVERSIBLE, REASON_IRREVERSIBLE)
    if element.submits:
        return _grade_for_submit(element)
    # 양식 밖의 단추도 글이 등록이나 변경을 뜻하면 승인을 받습니다.
    if _CHANGE_WORDS.search(element.label) is not None:
        return _raise(PermissionGrade.REVERSIBLE, REASON_CHANGE)
    return None


def grade_for_fill(element: PageElement, page: PageView, *, submit: bool) -> GradeRaise | None:
    """
    입력 칸에 글을 넣는 동작의 등급을 정합니다.

    @param element: 글을 넣을 칸
    @param page: 칸이 있는 페이지
    @param submit: 넣은 뒤 제출할지
    @returns: 올릴 등급과 까닭. 가벼운 변경으로 두면 None
    """
    if element.is_payment:
        return _raise(PermissionGrade.FORBIDDEN, REASON_PAYMENT)
    if submit and page.has_payment_form:
        return _raise(PermissionGrade.FORBIDDEN, REASON_PAYMENT)
    if element.is_password:
        return _raise(PermissionGrade.REVERSIBLE, REASON_LOGIN)
    if not submit:
        return None
    return _grade_for_submit(element)


def click_only_moves_view(element: PageElement, page: PageView) -> bool:
    """
    누르는 동작이 보는 화면을 옮기기만 하는지 봅니다(링크 이동, 검색 단추).

    @param element: 누를 요소
    @param page: 요소가 있는 페이지
    @returns: 화면을 옮기기만 하면 True
    """
    if element.navigates:
        return True
    is_search_button = element.submits and element.is_search
    return is_search_button and grade_for_click(element, page) is None


def fill_only_moves_view(element: PageElement, page: PageView, *, submit: bool) -> bool:
    """
    글을 넣는 동작이 검색어를 넣어 찾는 것뿐인지 봅니다.

    @param element: 글을 넣을 칸
    @param page: 칸이 있는 페이지
    @param submit: 넣은 뒤 제출할지
    @returns: 검색 칸에 넣는 것이면 True
    """
    return element.is_search and grade_for_fill(element, page, submit=submit) is None
