"""
@file situation.py
@description 컨텍스트(HRN-CTX-01) — 이번 입력에 붙이는 상황 정보, 기억, 알림 블록의 글을 만듭니다.
@module harness.context.situation

날짜와 시각처럼 턴마다 바뀌는 것은 system 메시지가 아니라 여기에 둡니다. 한 번 붙은 블록은
기록에 그대로 남고, 지난 메시지는 고치지 않습니다(앞부분 재사용).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

_WEEKDAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")
_CHANNEL_LABELS = {"voice": "음성", "screen": "화면"}
_WINDOW_TITLE_LIMIT = 60
_UNSAFE_TITLE_CHARACTERS = re.compile(r"[<>\r\n\t]+")

# 기억 블록의 머리말은 OpenJarvis의 형식을 그대로 따릅니다(D10).
MEMORY_HEADER = "The following durable facts were remembered from prior conversations."


class InputChannel(StrEnum):
    """입력 경로. 답의 형식(소리로 읽을지, 화면에 보일지)을 정합니다."""

    VOICE = "voice"
    SCREEN = "screen"


@dataclass(frozen=True)
class Situation:
    """
    이번 입력의 상황 정보.

    @param now: 지금 시각(시간대가 있는 값)
    @param timezone: 사용자의 시간대 이름(환경변수에서 읽은 값)
    @param channel: 입력 경로
    @param pc_mode: GPU 운영 모드의 이름("일반", "양보", "최소")
    @param active_window: 활성 창의 이름. 모르면 None
    @param running_jobs: 진행 중인 작업 수
    @param alarms_left_today: 오늘 남은 알람 수
    @param user_name: 사용자가 정한, 프라이데이가 자신을 부르는 이름. 정하지 않았으면 None
    """

    now: datetime
    timezone: str
    channel: InputChannel
    pc_mode: str = "일반"
    active_window: str | None = None
    running_jobs: int = 0
    alarms_left_today: int = 0
    user_name: str | None = None


def _count_label(count: int, noun: str) -> str:
    """수를 "작업 1건"이나 "작업 없음" 같은 글로 바꿉니다."""
    if count <= 0:
        return f"{noun} 없음"
    return f"{noun} {count}건"


def _safe_window_title(title: str) -> str:
    """창 이름은 다른 프로그램이 정한 글이므로, 꼬리표로 읽힐 글자를 빼고 길이를 줄입니다."""
    cleaned = _UNSAFE_TITLE_CHARACTERS.sub(" ", title).strip()
    return cleaned[:_WINDOW_TITLE_LIMIT]


def format_situation(situation: Situation) -> str:
    """
    상황 정보 블록의 글을 만듭니다.

    @param situation: 상황 정보
    @returns `<situation>` 꼬리표 안에 들어갈 글
    """
    local_time = situation.now.astimezone(ZoneInfo(situation.timezone))
    weekday = _WEEKDAYS[local_time.weekday()]
    half = "오전" if local_time.hour < 12 else "오후"
    # 24시간 꼴만 있으면 작은 모델이 오전·오후 없이 "9시 12분"이라고 답해, 읽는 꼴을 함께 적습니다.
    spoken = f"{half} {local_time.hour % 12 or 12}시 {local_time.minute}분"
    time_line = f"시각: {local_time:%Y-%m-%d} {weekday} {local_time:%H:%M} = {spoken} ({situation.timezone})"

    pc_line = f"PC: {situation.pc_mode} 모드"
    if situation.active_window:
        pc_line = f"{pc_line}, 활성 창 {_safe_window_title(situation.active_window)}"

    jobs = _count_label(situation.running_jobs, "작업")
    alarms = _count_label(situation.alarms_left_today, "오늘 남은 알람")

    lines = [
        time_line,
        f"입력: {_CHANNEL_LABELS[situation.channel.value]}",
        pc_line,
        f"진행 중: {jobs}, {alarms}",
    ]
    # 사용자가 적은 글이므로 창 이름처럼 꼬리표로 읽힐 글자를 뺍니다. 없으면 줄을 붙이지 않습니다.
    user_name = _safe_window_title(situation.user_name or "")
    if user_name:
        lines.append(f"부르는 이름: {user_name}")
    return "\n".join(lines)


def format_memories(memories: Sequence[str]) -> str:
    """
    기억 블록의 글을 만듭니다. 머리말 한 줄 뒤에 기억을 한 줄씩 적습니다.

    @param memories: 이번 말과 관련해 찾은 기억(믿지 않는 기억은 넘기기 전에 뺍니다)
    @returns `<memory>` 꼬리표 안에 들어갈 글
    """
    lines = [MEMORY_HEADER]
    lines.extend(f"- {' '.join(memory.split())}" for memory in memories)
    return "\n".join(lines)
