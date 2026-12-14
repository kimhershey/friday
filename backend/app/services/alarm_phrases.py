"""
@file alarm_phrases.py
@description service 계층(SVC-SCHD) — 울리는 알람과 알림에 한 대답("일어났어", "5분만 더")을 가려내는 규칙과 답하는 문구입니다(SC-02, SC-03).
@module backend.app.services.alarm_phrases

조금 뒤에 다시 울려 달라는 말이 하나라도 있으면 미루기로 봅니다. 잠결에 한 말로 알람이 아주 꺼지는
것보다 한 번 더 울리는 편이 안전하기 때문입니다. 어느 쪽인지 알 수 없는 말은 대답으로 보지 않습니다.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from shared.domain.schedule_phrases import to_digits

_NOT_LETTERS = re.compile(r"[^0-9A-Za-z가-힣]+")
_MINUTES = re.compile(r"(\d{1,3})분")

# 조금 뒤에 다시 울려 달라는 말에 들어 있는 낱말(빈칸을 뺀 글에서 찾습니다).
_SNOOZE_WORDS = (
    "분만",
    "분뒤",
    "분후",
    "분있다",
    "분이따",
    "조금만",
    "좀만",
    "잠깐만",
    "조금더",
    "좀더",
    "더잘",
    "이따가",
    "이따",
    "나중에",
    "다시울",
    "다시깨",
)
# 알람을 끄라는 말에 들어 있는 낱말.
_DISMISS_WORDS = (
    "일어났",
    "일어날게",
    "일어난다",
    "일어나겠",
    "깼어",
    "깼습니다",
    "깼다",
    "알았어",
    "알겠어",
    "알겠습니다",
    "확인했",
)
# "알람"이나 "알림"과 함께 나오면 끄라는 뜻인 말("알람 좀 꺼", "알람 그만 울려").
_NAMES = ("알람", "알림")
_OFF_STEMS = ("꺼", "끄", "그만", "멈", "중지", "정지", "종료")
# 그 말만 했을 때 끄라는 뜻으로 보는 짧은 말.
_OFF_COMMANDS = frozenset({"꺼", "꺼줘", "꺼라", "됐어"})
# 그 말만 했을 때 하던 일을 멈추라는 뜻으로도 쓰는 짧은 말. 소리가 울리는 알람에만 끄라는 뜻으로 봅니다.
_STOP_COMMANDS = frozenset(
    {
        "그만",
        "그만해",
        "그만해줘",
        "멈춰",
        "멈춰줘",
        "정지",
        "중지",
        "스톱",
        "조용",
        "조용히해",
    }
)

NOTICE_DISMISSED = "네, 알람을 껐습니다."
NOTICE_REMINDER_DISMISSED = "네, 알림을 껐습니다."
# 미리 소리로 만들어 두는 안내(VR-02).
FIXED_NOTICES: tuple[str, ...] = (NOTICE_DISMISSED, NOTICE_REMINDER_DISMISSED)
_NOTICE_SNOOZED = "네, {minutes}분 뒤에 다시 울리겠습니다."
_NOTICE_REMINDER_SNOOZED = "네, {minutes}분 뒤에 다시 알려 드리겠습니다."


class AlarmAnswerKind(StrEnum):
    """울리는 알람에 한 대답의 종류."""

    DISMISS = "dismiss"
    SNOOZE = "snooze"


@dataclass(frozen=True)
class AlarmAnswer:
    """
    울리는 알람에 한 대답.

    @param kind: 끄기인지 미루기인지
    @param minutes: 미루는 시간(분). 말하지 않았으면 None
    @param is_stop_command: "그만"처럼 하던 일을 멈추라는 뜻으로도 쓰는 말만 했는지.
        소리가 울리는 알람이 없으면 이 말은 대답으로 보지 않고 멈춤 명령으로 넘깁니다.
    """

    kind: AlarmAnswerKind
    minutes: int | None = None
    is_stop_command: bool = False


def classify_alarm_answer(text: str, *, call_name: str) -> AlarmAnswer | None:
    """
    알아들은 말이 울리는 알람이나 알림에 한 대답인지 가려냅니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @returns: 대답. 알람이나 알림에 한 말로 볼 수 없으면 None
    """
    letters = _NOT_LETTERS.sub("", to_digits(text))
    name = _NOT_LETTERS.sub("", call_name)
    if name and letters.startswith(name):
        letters = letters[len(name) :]

    # 미루기: 몇 분인지 말했으면 그만큼, 아니면 기본값으로 미룹니다.
    if any(word in letters for word in _SNOOZE_WORDS):
        found = _MINUTES.search(letters)
        minutes = int(found.group(1)) if found is not None else None
        return AlarmAnswer(kind=AlarmAnswerKind.SNOOZE, minutes=minutes or None)

    # 끄기: 하던 일을 멈추라는 뜻으로도 쓰는 말은 따로 표시해 둡니다.
    if letters in _STOP_COMMANDS:
        return AlarmAnswer(kind=AlarmAnswerKind.DISMISS, is_stop_command=True)
    is_named = any(name in letters for name in _NAMES)
    names_off = is_named and any(stem in letters for stem in _OFF_STEMS)
    has_dismiss_word = any(word in letters for word in _DISMISS_WORDS)
    if letters in _OFF_COMMANDS or names_off or has_dismiss_word:
        return AlarmAnswer(kind=AlarmAnswerKind.DISMISS)
    return None


def dismissed_notice(*, has_alarm: bool) -> str:
    """
    끈 뒤에 하는 말.

    @param has_alarm: 끈 것 가운데 알람이 있는지. 알림만 껐으면 False
    """
    return NOTICE_DISMISSED if has_alarm else NOTICE_REMINDER_DISMISSED


def snoozed_notice(minutes: int, *, has_alarm: bool = True) -> str:
    """
    미룬 뒤에 하는 말.

    @param minutes: 다시 울리기까지의 시간(분)
    @param has_alarm: 미룬 것 가운데 알람이 있는지. 알림만 미뤘으면 False
    """
    template = _NOTICE_SNOOZED if has_alarm else _NOTICE_REMINDER_SNOOZED
    return template.format(minutes=minutes)
