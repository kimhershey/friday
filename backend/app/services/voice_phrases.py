"""
@file voice_phrases.py
@description service 계층(SVC-VOICE) — 답을 만들 수 없을 때 대신 말하는 안내 문구와, 멈춤 명령을 가려내는 규칙입니다.
@module backend.app.services.voice_phrases

음성 입력에는 언제나 음성으로 답합니다(VR-01). 오류가 나면 내부 오류 문구 대신
무엇이 안 됐는지와 다음에 할 수 있는 것을 말합니다(VR-11).
"""

import re

# 말을 글로 바꾸지 못했을 때.
NOTICE_NOT_HEARD = "죄송해요, 방금 말씀을 알아듣지 못했어요. 다시 한번 말씀해 주세요."
# 답을 만들지 못했을 때.
NOTICE_NO_ANSWER = "죄송해요, 지금은 답을 만들지 못했어요. 잠시 뒤에 다시 말씀해 주세요."
# 답에 소리 내어 읽을 것이 없을 때(코드나 표뿐인 답, VR-05).
NOTICE_ON_SCREEN = "답을 화면에 적어 두었어요."
# 멈춤 명령을 따랐을 때.
NOTICE_STOPPED = "네, 멈췄어요."

# 턴을 시작하지 못한 까닭(API 오류 코드)마다의 안내.
_NOTICES_BY_ERROR_CODE = {
    "slot_empty": "대화 모델이 아직 정해지지 않았어요. 모델 창에서 모델을 골라 주세요.",
    "engine_loading": "모델을 올리는 중이에요. 잠시 뒤에 다시 말씀해 주세요.",
    "engine_unavailable": "지금은 대화 모델을 쓸 수 없어요. 잠시 뒤에 다시 말씀해 주세요.",
    "conversation_busy": "앞선 답을 아직 쓰고 있어요. 끝난 뒤에 다시 말씀해 주세요.",
}

# 멈춤 명령으로 보는 말(VR-21). 빈칸과 문장 부호를 뺀 글로 견줍니다.
_STOP_COMMANDS = frozenset(
    {
        "그만",
        "그만해",
        "그만해줘",
        "그만해요",
        "멈춰",
        "멈춰줘",
        "멈춰요",
        "정지",
        "정지해",
        "정지해줘",
        "취소",
        "취소해",
        "취소해줘",
        "스톱",
    }
)
_NOT_LETTERS = re.compile(r"[^0-9A-Za-z가-힣]+")


def notice_for_error(code: str) -> str:
    """
    턴을 시작하지 못한 까닭에 맞는 안내 문구를 고릅니다.

    @param code: API 오류 코드
    @returns: 소리 내어 말할 문구
    """
    return _NOTICES_BY_ERROR_CODE.get(code, NOTICE_NO_ANSWER)


def is_stop_command(text: str, *, call_name: str) -> bool:
    """
    알아들은 말이 멈춤 명령인지 봅니다. "그만", "취소", "프라이데이 정지" 같은 짧은 말만 명령으로 봅니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @returns: 멈춤 명령이면 True
    """
    letters = _NOT_LETTERS.sub("", text)
    name = _NOT_LETTERS.sub("", call_name)
    if name and letters.startswith(name):
        letters = letters[len(name) :]
    return letters in _STOP_COMMANDS
