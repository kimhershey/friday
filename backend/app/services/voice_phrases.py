"""
@file voice_phrases.py
@description service 계층(SVC-VOICE) — 답 대신 말하는 안내 문구, 멈춤 명령과 답을 다시 듣는 명령을 가려내는 규칙, 승인을 말로 묻는 문구와 대답을 가려내는 규칙입니다.
@module backend.app.services.voice_phrases

음성 입력에는 언제나 음성으로 답합니다(VR-01). 오류가 나면 내부 오류 문구 대신
무엇이 안 됐는지와 다음에 할 수 있는 것을 말합니다(VR-11).

2·3등급 동작은 대상과 동작을 말로 묻고 음성 대답으로 승인을 받습니다(VR-08). 거부로 들리는 말이
하나라도 있으면 거부로 보고, 승인은 짧고 분명한 말만 인정합니다. 되돌릴 수 없는 동작(3등급)은
승인의 말로만 이루어진 대답만 승인으로 봅니다.
"""

import re
from collections.abc import Sequence
from enum import StrEnum
from urllib.parse import urlsplit

from backend.app.services.turn_progress import join_titles
from harness.messages import SourceRef, StopReport

# 말을 글로 바꾸지 못했을 때.
NOTICE_NOT_HEARD = "죄송합니다, 방금 말씀을 알아듣지 못했습니다. 다시 한번 말씀해 주십시오."
# 두 번 다시 물어도 알아듣지 못했을 때는 화면에 글로 적어 달라고 합니다(VR-09).
NOTICE_NOT_HEARD_USE_SCREEN = (
    "죄송합니다, 여러 번 알아듣지 못했습니다. 화면의 대화 판에 글로 적어 주십시오."
)
# 알아듣지 못해 다시 묻는 횟수. 이만큼 물은 뒤에도 못 들으면 화면 입력을 안내합니다.
MAX_NOT_HEARD_REASKS = 2
# 답을 만들지 못했을 때.
NOTICE_NO_ANSWER = "죄송합니다, 지금은 답을 만들지 못했습니다. 잠시 뒤에 다시 말씀해 주십시오."
# 답에 소리 내어 읽을 것이 없을 때(코드나 표뿐인 답, VR-05).
NOTICE_ON_SCREEN = "답을 화면에 적어 두었습니다."
# 답을 말했지만, 읽지 않은 내용(코드, 표, 주소, 긴 목록)이 화면에 더 있을 때(VR-05, UI-12).
NOTICE_MORE_ON_SCREEN = "자세한 내용은 화면에 적어 두었습니다."
# 답에 비밀번호, 인증번호, 토큰 같은 민감한 값이 있어 그 문장을 읽지 않을 때(VR-15).
NOTICE_SENSITIVE_HIDDEN = "비밀번호 같은 민감한 값은 소리 내어 읽지 않습니다. 화면에 적어 두었으니 거기서 확인해 주십시오."
# 멈춤 명령을 따랐을 때.
NOTICE_STOPPED = "네, 멈췄습니다."
# "다시 말해 줘"라고 했는데 들려줄 답이 아직 없을 때(VR-13).
NOTICE_NOTHING_TO_REPEAT = "아직 다시 들려드릴 답이 없습니다."
# 멈춘 턴이 도구로 어디까지 했는지 알리는 말(AG-03). 일의 이름 뒤에 조사와 함께 붙입니다.
_STOPPED_DONE = "이미 마쳤습니다."
_STOPPED_FAILED = "실패했습니다."
_STOPPED_UNFINISHED = "하던 중에 멈춰서, 끝났는지 확인이 필요합니다."
_STOPPED_SKIPPED = "하지 않았습니다."

# 도구를 쓰기 전에 먼저 하는 대답(VR-21). 모델이 스스로 먼저 말했으면 쓰지 않습니다.
NOTICE_WILL_CHECK = "네, 확인해 보겠습니다."
NOTICE_WILL_DO = "네. 알겠습니다."
# 승인을 받은 뒤 수행하기 전에 하는 말.
NOTICE_PROCEEDING = "네, 진행하겠습니다."
# 수행이 길어질 때 하는 말(AG-02). 앞에 하는 일의 이름을 붙입니다.
_STILL_WORKING = "{title}, 아직 하는 중입니다. 조금만 기다려 주십시오."
# 승인의 대답을 가려내지 못했을 때 다시 묻는 말.
NOTICE_ANSWER_UNCLEAR = "진행하려면 네, 그만두려면 아니요라고 답해 주십시오."
NOTICE_ANSWER_UNCLEAR_STRICT = "되돌릴 수 없는 동작이라 분명한 대답이 필요합니다. 진행하려면 네, 그만두려면 아니요라고만 답해 주십시오."

# 턴을 시작하지 못한 까닭(API 오류 코드)마다의 안내.
_NOTICES_BY_ERROR_CODE = {
    "slot_empty": "대화 모델이 아직 정해지지 않았습니다. 모델 창에서 모델을 골라 주십시오.",
    "gpu_yielded": "지금은 다른 프로그램에 GPU를 양보하고 있어서 답할 수 없습니다. 그 프로그램을 끝내면 다시 답하겠습니다.",
    "engine_loading": "모델을 올리는 중입니다. 잠시 뒤에 다시 말씀해 주십시오.",
    "engine_unavailable": "지금은 대화 모델을 쓸 수 없습니다. 잠시 뒤에 다시 말씀해 주십시오.",
    "conversation_busy": "앞선 답을 아직 쓰고 있습니다. 끝난 뒤에 다시 말씀해 주십시오.",
}

# 최소 모드라 말을 알아듣거나 답할 수 없을 때(VR-02). 음성 서버가 내려가 있어 미리 만든 소리로 나갑니다.
# 최소 모드는 양보할 프로그램이 켜져 있는 동안에만 들어갑니다(NF-03).
NOTICE_MINIMAL_MODE = "지금은 다른 프로그램에 GPU를 양보하고 있어서 말을 알아듣거나 답할 수 없습니다. 그 프로그램을 끝낸 뒤에 다시 불러 주십시오."

# 미리 소리로 만들어 두는 안내(VR-02). 음성 합성 서버를 쓸 수 없을 때에도 이 말들은 소리로 나갑니다.
FIXED_NOTICES: tuple[str, ...] = (
    NOTICE_MINIMAL_MODE,
    NOTICE_NOT_HEARD,
    NOTICE_NOT_HEARD_USE_SCREEN,
    NOTICE_NO_ANSWER,
    *_NOTICES_BY_ERROR_CODE.values(),
    NOTICE_ON_SCREEN,
    NOTICE_MORE_ON_SCREEN,
    NOTICE_SENSITIVE_HIDDEN,
    NOTICE_STOPPED,
    NOTICE_NOTHING_TO_REPEAT,
    NOTICE_WILL_CHECK,
    NOTICE_WILL_DO,
    NOTICE_PROCEEDING,
    NOTICE_ANSWER_UNCLEAR,
    NOTICE_ANSWER_UNCLEAR_STRICT,
)

# 대화 모델을 쓸 수 없다는 오류 코드. 최소 모드에서는 까닭을 모드로 말합니다.
_MODEL_MISSING_CODES = frozenset(
    {"slot_empty", "gpu_yielded", "engine_loading", "engine_unavailable"}
)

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
# 직전 답을 그대로 다시 들려 달라는 말(VR-13). 빈칸과 문장 부호를 뺀 글로 견줍니다.
_REPEAT_COMMANDS = frozenset(
    {
        "다시말해",
        "다시말해줘",
        "다시말해줄래",
        "다시말해봐",
        "다시말해주세요",
        "다시말씀해주세요",
        "다시한번말해",
        "다시한번말해줘",
        "다시한번말해주세요",
        "한번더말해",
        "한번더말해줘",
        "한번더말해주세요",
        "다시들려줘",
        "다시들려주세요",
        "다시읽어줘",
        "방금뭐라고했어",
        "뭐라고했어",
        "뭐라고",
    }
)
# 끊긴 답을 끊긴 곳부터 이어 말하라는 말(VR-13).
_CONTINUE_COMMANDS = frozenset(
    {
        "계속",
        "계속해",
        "계속해줘",
        "계속해봐",
        "계속해요",
        "계속해주세요",
        "계속말해",
        "계속말해줘",
        "계속말해주세요",
        "이어서말해",
        "이어서말해줘",
        "이어서말해주세요",
        "이어서해",
        "이어서해줘",
        "마저말해",
        "마저말해줘",
        "마저말해주세요",
    }
)
_NOT_LETTERS = re.compile(r"[^0-9A-Za-z가-힣]+")


def notice_for_error(code: str, *, is_minimal_mode: bool = False) -> str:
    """
    턴을 시작하지 못한 까닭에 맞는 안내 문구를 고릅니다.

    @param code: API 오류 코드
    @param is_minimal_mode: 지금이 최소 모드인지. 모델이 없는 까닭을 모드로 말합니다(VR-02).
    @returns: 소리 내어 말할 문구
    """
    if is_minimal_mode and code in _MODEL_MISSING_CODES:
        return NOTICE_MINIMAL_MODE
    return _NOTICES_BY_ERROR_CODE.get(code, NOTICE_NO_ANSWER)


def still_working_notice(title: str) -> str:
    """
    수행이 길어질 때, 아직 하는 중이라고 알리는 말을 만듭니다(AG-02).

    @param title: 하고 있는 일의 이름
    @returns: 소리 내어 말할 글
    """
    return _STILL_WORKING.format(title=title)


def _with_topic_particle(words: str) -> str:
    """
    말 뒤에 "은"이나 "는"을 붙입니다. 마지막 글자에 받침이 있으면 "은"입니다.

    @param words: 조사를 붙일 말
    @returns: 조사를 붙인 말. 마지막 글자가 한글이 아니면 "는"을 붙입니다.
    """
    last = words[-1:]
    is_hangul = "가" <= last <= "힣"
    has_final_consonant = is_hangul and (ord(last) - ord("가")) % 28 != 0
    return f"{words}{'은' if has_final_consonant else '는'}"


def stop_notice(report: StopReport | None) -> str:
    """
    멈춤 명령을 따른 뒤에 하는 말을 만듭니다. 멈춘 턴이 도구를 썼으면 어디까지 했는지도 말합니다(AG-03).

    @param report: 멈춘 턴이 그때까지 한 일. 멈춘 턴이 없거나 도구를 쓰지 않았으면 None
    @returns: 소리 내어 말할 글
    """
    if report is None:
        return NOTICE_STOPPED
    sentences = [NOTICE_STOPPED]
    parts = (
        (report.done, _STOPPED_DONE),
        (report.failed, _STOPPED_FAILED),
        (report.unfinished, _STOPPED_UNFINISHED),
        (report.skipped, _STOPPED_SKIPPED),
    )
    for titles, ending in parts:
        if titles:
            sentences.append(f"{_with_topic_particle(join_titles(titles))} {ending}")
    return " ".join(sentences)


def is_stop_command(text: str, *, call_name: str) -> bool:
    """
    알아들은 말이 멈춤 명령인지 봅니다. "그만", "취소", "프라이데이 정지" 같은 짧은 말만 명령으로 봅니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @returns: 멈춤 명령이면 True
    """
    return _command_letters(text, call_name=call_name) in _STOP_COMMANDS


class AnswerCommand(StrEnum):
    """앞서 한 답을 다시 듣거나 이어 듣는 명령(VR-13)."""

    # 직전 답을 그대로 다시 들려줍니다.
    REPEAT = "repeat"
    # 끊긴 답을 끊긴 곳부터 이어 말합니다.
    CONTINUE = "continue"


def answer_command(text: str, *, call_name: str) -> AnswerCommand | None:
    """
    알아들은 말이 앞서 한 답을 다시 듣거나 이어 듣는 명령인지 봅니다. "다시 말해 줘",
    "프라이데이, 계속해" 같은 짧은 말만 명령으로 봅니다. "더 자세히", "짧게"는 모델이 다룹니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @returns: 명령의 종류. 명령이 아니면 None
    """
    letters = _command_letters(text, call_name=call_name)
    if letters in _REPEAT_COMMANDS:
        return AnswerCommand.REPEAT
    if letters in _CONTINUE_COMMANDS:
        return AnswerCommand.CONTINUE
    return None


def is_call_only(text: str, *, call_name: str) -> bool:
    """
    알아들은 말이 부르는 이름뿐인지 봅니다. "프라이데이", "프라이데이?", "프라이데이 프라이데이"처럼
    부르기만 한 말은 모델에 넘기지 않고 호출로 다룹니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름
    @returns: 부르는 이름 말고 다른 말이 없으면 True
    """
    letters = _NOT_LETTERS.sub("", text).lower()
    name = _NOT_LETTERS.sub("", call_name).lower()
    # 이름이 한 번도 없으면 호출이 아닙니다. 이름을 모두 떼고 남는 말이 없어야 부르기만 한 말입니다.
    if not name or name not in letters:
        return False
    return letters.replace(name, "") == ""


# 음성 인식 모델이 잡음이나 조용한 소리에서 지어내는 글. 학습한 영상 자막의 끝인사와 제작 표시에서
# 온 것이라 사람이 비서에게 하는 말과 겹치지 않습니다. 빈칸과 문장 부호를 뺀 소문자 글과 견줍니다.
# "감사합니다", "네"처럼 사용자가 실제로 하는 짧은 말은 넣지 않습니다.
_RECOGNITION_ARTIFACTS = re.compile(
    "(?:"
    + "|".join(
        (
            r"(?:오늘도|끝까지|지금까지)?(?:영상(?:을|끝까지)?)?시청해주(?:셔서|신여러분)"
            r"(?:대단히|정말|진심으로)?(?:감사합니다|감사드립니다|고맙습니다)",
            r"(?:구독(?:과|이랑|하고)?좋아요|좋아요(?:와|랑|하고)?구독)(?:와|과)?(?:알림설정)?"
            r"(?:도|까지)?(?:꼭)?(?:부탁드립니다|부탁드려요|부탁해요|눌러주세요)?",
            r"다음(?:영상|시간)에서?(?:또)?(?:만나요|뵙겠습니다|봐요)",
            r"(?:한글)?자막(?:by|제공|제작)[0-9a-z가-힣]{0,12}",
            r"(?:mbc|kbs|sbs|ytn|jtbc)뉴스[가-힣]{2,6}입니다",
            r"(?:thanks|thankyou)(?:somuch)?forwatching",
            r"(?:please)?(?:likeand)?subscribe(?:tomychannel)?",
            r"subtitlesby[0-9a-z]{0,40}",
        )
    )
    + ")+"
)
# 소리를 글로 적은 표시("(음악)", "[박수]"). 말이 아니라 들린 소리의 설명입니다.
_SOUND_NOTE = re.compile(r"\s*[(\[（【][^)\]）】]{1,12}[)\]）】]\s*")


def is_recognition_artifact(text: str, *, call_name: str) -> bool:
    """
    알아들은 글이 사람의 말이 아니라 음성 인식이 잡음에서 지어낸 글인지 봅니다.

    영상 자막의 끝인사("시청해 주셔서 감사합니다"), 제작 표시("한글자막 by …"), 소리의 설명("(음악)"),
    읽을 글자가 하나도 없는 글이 그런 글입니다. 글 전체가 그런 문구로만 되어 있을 때만 그렇게 봅니다.
    "구독과 좋아요 누르는 법 알려 줘"처럼 다른 말이 섞여 있으면 사람의 말입니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @returns: 지어낸 글이면 True. 부르는 이름뿐인 말은 지어낸 글이 아닙니다(`is_call_only`가 다룸).
    """
    if _SOUND_NOTE.fullmatch(text) is not None:
        return True
    letters = _command_letters(text.lower(), call_name=call_name.lower())
    if not letters:
        # 부르는 이름만 남기고 사라졌으면 호출이고, 처음부터 읽을 글자가 없었으면 잡음입니다.
        return not starts_with_call_name(text, call_name=call_name)
    return _RECOGNITION_ARTIFACTS.fullmatch(letters) is not None


def starts_with_call_name(text: str, *, call_name: str) -> bool:
    """
    알아들은 말이 부르는 이름으로 시작하는지 봅니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름
    @returns: 부르는 이름으로 시작하면 True
    """
    letters = _NOT_LETTERS.sub("", text).lower()
    name = _NOT_LETTERS.sub("", call_name).lower()
    return bool(name) and letters.startswith(name)


def _command_letters(text: str, *, call_name: str) -> str:
    """명령과 견줄 글을 만듭니다: 빈칸과 문장 부호를 빼고, 앞에 붙은 부르는 이름을 뗍니다."""
    letters = _NOT_LETTERS.sub("", text)
    name = _NOT_LETTERS.sub("", call_name)
    if name and letters.startswith(name):
        letters = letters[len(name) :]
    return letters


class ApprovalAnswer(StrEnum):
    """승인을 묻는 말에 사용자가 한 대답."""

    APPROVE = "approve"
    DENY = "deny"
    # 승인인지 거부인지 알 수 없습니다. 다시 묻습니다.
    UNCLEAR = "unclear"


# 물음에 넣는 대상의 최대 길이. 긴 경로나 글은 앞부분만 읽습니다.
_MAX_SPOKEN_TARGET_CHARACTERS = 80
_IRREVERSIBLE_PHRASE = "되돌릴 수 없"

# 거부로 보는 말. 빈칸을 뺀 글 어디에든 있으면 거부입니다(잘못 듣더라도 하지 않는 쪽이 안전합니다).
_DENY_PARTS = (
    "아니",
    "아닙",
    "아뇨",
    "안해",
    "하지않",
    "안돼",
    "안되",
    "하지마",
    "하지말",
    "취소",
    "그만",
    "싫어",
    "말아",
    "멈춰",
    "잠깐",
    "됐어",
)
_DENY_WORDS = frozenset({"no", "nope", "stop", "cancel", "노"})

# 승인의 말. 3등급은 대답 전체가 이 낱말들로만 이루어져야 합니다.
_AFFIRM = r"네|예|응|넵|옙|그래|그래요|맞아|맞아요|맞습니다|승인|승인해|승인합니다|진행해|진행하세요|yes|ok|okay|오케이"
_FOLLOW = r"진행|해|줘|주세요|해줘|지워|부탁해|부탁해요|부탁합니다|좋아|좋아요|그렇게"
_STRICT_APPROVAL = re.compile(rf"^(?:{_AFFIRM})(?:{_AFFIRM}|{_FOLLOW})*$")
# 2등급은 승인의 말로 시작하는 짧은 대답도 승인으로 봅니다("네 꺼 줘", "응 닫아").
_LENIENT_FIRST_WORDS = frozenset(
    {*_AFFIRM.split("|"), "좋아", "좋아요", "해줘", "부탁해", "부탁해요", "부탁합니다"}
)
_LENIENT_WHOLE = re.compile(rf"^(?:{_AFFIRM}|{_FOLLOW}|어)+$")
_MAX_STRICT_LETTERS = 12
_MAX_LENIENT_WORDS = 4
_NOT_WORD_LETTERS = re.compile(r"[^0-9A-Za-z가-힣]+")


def approval_question(
    title: str, target: str | None, impact: str | None, *, is_irreversible: bool
) -> str:
    """
    승인을 말로 묻는 문장을 만듭니다. 대상과 동작을 말하고, 되돌릴 수 없으면 그 점도 말합니다(VR-08).

    @param title: 하려는 동작("기억 지우기")
    @param target: 동작의 대상. 없으면 말하지 않습니다.
    @param impact: 수행하면 생기는 일. 없으면 말하지 않습니다.
    @param is_irreversible: 되돌릴 수 없는 동작(3등급)인지
    @returns: 소리 내어 물을 글
    """
    sentences = [f"확인이 필요한 동작입니다. {title}."]
    if target:
        spoken_target = target.strip()
        if len(spoken_target) > _MAX_SPOKEN_TARGET_CHARACTERS:
            spoken_target = spoken_target[:_MAX_SPOKEN_TARGET_CHARACTERS] + " 등"
        sentences.append(f"대상은 {spoken_target}.")
    if impact:
        sentences.append(impact.strip())
    # 되돌릴 수 없다는 말이 영향에 이미 있으면 거듭 말하지 않습니다.
    has_said_irreversible = impact is not None and _IRREVERSIBLE_PHRASE in impact
    if is_irreversible and not has_said_irreversible:
        sentences.append("되돌릴 수 없는 동작입니다.")
    sentences.append("진행하시겠습니까?")
    return " ".join(sentences)


def classify_approval_answer(text: str, *, call_name: str, is_strict: bool) -> ApprovalAnswer:
    """
    승인을 묻는 말에 한 대답이 승인인지, 거부인지, 알 수 없는지 가려냅니다.

    @param text: 알아들은 말
    @param call_name: 부르는 이름. 말 앞에 붙어 있으면 떼고 봅니다.
    @param is_strict: 승인의 말로만 이루어진 대답만 승인으로 볼지(3등급)
    @returns: 승인, 거부, 알 수 없음 가운데 하나
    """
    # 1) 낱말로 나누고, 앞에 붙은 부르는 이름을 뗍니다.
    words = _NOT_WORD_LETTERS.sub(" ", text).lower().split()
    name = _NOT_LETTERS.sub("", call_name).lower()
    if words and name and words[0] == name:
        words = words[1:]
    if not words:
        return ApprovalAnswer.UNCLEAR
    letters = "".join(words)

    # 2) 거부로 들리는 말이 하나라도 있으면 거부입니다.
    has_deny_part = any(part in letters for part in _DENY_PARTS)
    has_deny_word = any(word in _DENY_WORDS for word in words)
    if has_deny_part or has_deny_word:
        return ApprovalAnswer.DENY

    # 3) 승인의 말로만 이루어진 짧은 대답은 언제나 승인입니다.
    is_plain_approval = (
        len(letters) <= _MAX_STRICT_LETTERS and _STRICT_APPROVAL.fullmatch(letters) is not None
    )
    if is_plain_approval:
        return ApprovalAnswer.APPROVE
    if is_strict:
        return ApprovalAnswer.UNCLEAR

    # 4) 2등급은 승인의 말로 시작하는 짧은 대답도 승인으로 봅니다.
    if len(words) > _MAX_LENIENT_WORDS:
        return ApprovalAnswer.UNCLEAR
    starts_with_approval = words[0] in _LENIENT_FIRST_WORDS
    is_approval_only = _LENIENT_WHOLE.fullmatch(letters) is not None
    if starts_with_approval or is_approval_only:
        return ApprovalAnswer.APPROVE
    return ApprovalAnswer.UNCLEAR


# 음성으로 이름을 드는 출처의 최대 수. 넘는 것은 수만 말합니다.
MAX_SPOKEN_SOURCES = 2
# 소리 내어 말하는 출처 이름의 최대 글자 수.
_MAX_SOURCE_NAME_CHARACTERS = 30
# 페이지 제목에서 글의 제목과 사이트의 이름을 가르는 표시.
_TITLE_SEPARATORS = (" - ", " | ", " : ", " — ", " – ", " · ")
_SOURCES = "출처는 {names}입니다."
_SOURCES_MORE = "출처는 {names} 외 {rest}곳입니다."


def source_name(source: SourceRef) -> str:
    """
    출처 하나를 소리 내어 말할 이름으로 줄입니다. 주소는 말하지 않습니다(WB-01).

    페이지 제목이 "글의 제목 - 사이트 이름" 꼴이면 사이트 이름을, 아니면 주소의 사이트 이름을 씁니다.

    @param source: 찾아본 웹 자료
    @returns: 말할 이름
    """
    for separator in _TITLE_SEPARATORS:
        if separator not in source.title:
            continue
        name = source.title.rsplit(separator, 1)[1].strip()
        if 0 < len(name) <= _MAX_SOURCE_NAME_CHARACTERS:
            return name
    host = urlsplit(source.url).hostname or source.title
    return host.removeprefix("www.")


def sources_notice(sources: Sequence[SourceRef]) -> str:
    """
    답 뒤에 덧붙여 말하는 출처 안내를 만듭니다. 이름은 몇 개만 들고 나머지는 수로 말합니다.

    @param sources: 답을 만들 때 찾아본 웹 자료. 하나 이상이어야 합니다.
    @returns: 소리 내어 말할 글
    """
    names = list(dict.fromkeys(source_name(source) for source in sources))
    spoken = ", ".join(names[:MAX_SPOKEN_SOURCES])
    rest = len(names) - MAX_SPOKEN_SOURCES
    if rest > 0:
        return _SOURCES_MORE.format(names=spoken, rest=rest)
    return _SOURCES.format(names=spoken)
