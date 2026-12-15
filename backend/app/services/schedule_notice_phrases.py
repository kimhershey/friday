"""
@file schedule_notice_phrases.py
@description service 계층(SVC-SCHD) — 알림, 놓친 예약, 명령 예약의 결과, 듣지 못한 보고를 알릴 때 하는 말입니다(SC-03, SC-04, SC-06, VR-12).
@module backend.app.services.schedule_notice_phrases

모델을 쓰지 않고 정해 둔 틀로 말합니다. 모델이 내려가 있어도 알림은 나가야 하기 때문입니다.
"""

from collections.abc import Sequence

from shared.protocol.host_control import PowerAction

# 소리 내어 읽는 이름의 최대 건수. 넘는 것은 "외 N건"으로 줄입니다.
_MAX_SPOKEN_TITLES = 3

_REMINDER = "알림입니다. {title} 시간입니다."
_REMINDER_UNNAMED = "알림입니다. 맞춰 둔 시간이 됐습니다."
_MISSED = "제때 하지 못한 예약이 {count}건 있습니다. {names}."
_MISSED_BOTH = "{skipped}건은 건너뛰었고 {late}건은 지금 수행합니다."
_MISSED_SKIPPED = "건너뛰었습니다."
_MISSED_LATE = "지금 수행합니다."
_MORE = " 외 {count}건"
_COMMAND_DONE = "예약해 둔 {title} 결과입니다. {answer}"
_COMMAND_FAILED = "예약해 둔 일을 끝내지 못했습니다. {title}. {reason}"
# 듣지 못한 보고를 다음 대화에서 다시 알릴 때 소리 내어 읽는 최대 건수(VR-12).
_MAX_RECALLED = 3
_RECALL_ONE = "아까 전하지 못한 보고입니다. {text}"
_RECALL_MANY = "아까 전하지 못한 보고가 {count}건 있습니다. {texts}"
_RECALL_MORE = " 그 밖에 {count}건이 더 있습니다."

# 명령 예약을 끝내지 못했을 때 수행 기록에 남기는 까닭.
SUMMARY_NOT_READY = "모델이 준비되지 않아 수행하지 못했습니다."
SUMMARY_TIMED_OUT = "정해 둔 시간 안에 끝내지 못했습니다."
SUMMARY_STOPPED = "도중에 멈춰서 끝내지 못했습니다."
SUMMARY_ERROR = "수행하다 오류가 났습니다."
SUMMARY_RESTARTED = "수행하던 중에 프라이데이가 다시 시작됐습니다."
SUMMARY_NO_ANSWER = "끝냈지만 남긴 말이 없습니다."
_SUMMARY_REFUSED = (
    "허락한 등급을 넘는 동작({titles})은 사람이 없을 때 하지 않아 끝내지 못했습니다. "
    "하게 하려면 예약 창에서 이 예약이 쓸 수 있는 등급을 올리세요."
)
# 전원 예약의 결과로 수행 기록에 남기는 글.
SUMMARY_POWER_DONE = "예약한 대로 수행했습니다."
SUMMARY_POWER_FAILED = "호스트 에이전트가 전원 동작을 수행하지 못했습니다."
_POWER_DUE = "예약해 둔 {title} 시간입니다. 곧 수행합니다."
# "끝나면 다시 끄기"(PW-04)를 고른 명령 예약의 결과 뒤에 붙이는 글.
AFTER_PUT_BACK = {
    PowerAction.HIBERNATE: "끝난 뒤 PC를 다시 최대 절전으로 내렸습니다.",
    PowerAction.SLEEP: "끝난 뒤 PC를 다시 절전으로 내렸습니다.",
}
AFTER_IN_USE = "PC를 쓰고 계셔서 다시 끄지 않았습니다."
AFTER_BUSY = "다른 예약이 남아 있어 PC를 다시 끄지 않았습니다."
AFTER_UNKNOWN = "PC를 쓰고 계신지 확인하지 못해 다시 끄지 않았습니다."
AFTER_FAILED = "PC를 다시 끄지 못했습니다."


def refused_summary(titles: tuple[str, ...]) -> str:
    """
    무인 수행에서 거부된 동작이 있을 때 수행 기록에 남기는 까닭.

    @param titles: 거부된 동작의 이름. 같은 이름은 한 번만 적습니다.
    @returns: 수행 기록의 글
    """
    unique = list(dict.fromkeys(titles))
    return _SUMMARY_REFUSED.format(titles=", ".join(unique))


def reminder_notice(title: str) -> str:
    """
    알림이 돌아왔을 때 하는 말.

    @param title: 알림의 이름
    """
    name = title.strip()
    if not name:
        return _REMINDER_UNNAMED
    return _REMINDER.format(title=name)


def missed_report(titles: Sequence[str], *, skipped: int) -> str:
    """
    PC가 꺼져 있거나 잠들어 있어 제때 하지 못한 예약을 알리는 말.

    @param titles: 놓친 예약의 이름(돌아올 예정이던 순서)
    @param skipped: 그 가운데 건너뛴 건수. 나머지는 늦게라도 수행하는 것입니다.
    """
    count = len(titles)
    names = ", ".join(titles[:_MAX_SPOKEN_TITLES])
    if count > _MAX_SPOKEN_TITLES:
        names += _MORE.format(count=count - _MAX_SPOKEN_TITLES)
    head = _MISSED.format(count=count, names=names)

    # 건너뛴 것과 늦게라도 수행하는 것을 나눠 말합니다.
    late = count - skipped
    if skipped and late:
        tail = _MISSED_BOTH.format(skipped=skipped, late=late)
    elif skipped:
        tail = _MISSED_SKIPPED
    else:
        tail = _MISSED_LATE
    return f"{head} {tail}"


def command_done_notice(title: str, answer: str) -> str:
    """
    명령 예약을 끝냈을 때 하는 말. 모델이 남긴 답을 이어서 읽어 줍니다.

    @param title: 예약의 이름
    @param answer: 모델이 남긴 답
    """
    return _COMMAND_DONE.format(title=title.strip(), answer=answer)


def command_failed_notice(title: str, reason: str) -> str:
    """
    명령 예약을 끝내지 못했을 때 하는 말.

    @param title: 예약의 이름
    @param reason: 끝내지 못한 까닭(수행 기록에 남긴 글)
    """
    return _COMMAND_FAILED.format(title=title.strip(), reason=reason)


def power_due_notice(title: str, reason: str | None = None) -> str:
    """
    미뤄 둔 전원 동작의 시각이 됐을 때 하는 말.

    @param title: 예약의 이름(예: "PC 종료")
    @param reason: 시킨 것과 다르게 하는 까닭(종료를 최대 절전으로 바꿀 때). 없으면 None
    """
    notice = _POWER_DUE.format(title=title.strip())
    return notice if reason is None else f"{notice} {reason}"


def recall_notice(texts: Sequence[str]) -> str:
    """
    듣지 못한 보고를 다음 대화에서 다시 알리는 말(VR-12).

    @param texts: 듣지 못한 보고의 글(오래된 것부터). 하나 이상
    """
    if len(texts) == 1:
        return _RECALL_ONE.format(text=texts[0])
    notice = _RECALL_MANY.format(count=len(texts), texts=" ".join(texts[:_MAX_RECALLED]))
    more = len(texts) - _MAX_RECALLED
    if more > 0:
        notice += _RECALL_MORE.format(count=more)
    return notice
