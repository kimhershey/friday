"""
@file test_voice_phrases.py
@description 멈춤 명령과 답을 다시 듣는 명령을 가려내는 규칙, 오류별 안내 문구, 승인을 묻는 문구와 대답을 가려내는 규칙, 출처를 말하는 문구를 확인합니다.
@module backend.tests.test_voice_phrases
"""

import pytest

from backend.app.services.voice_phrases import (
    FIXED_NOTICES,
    NOTICE_MINIMAL_MODE,
    NOTICE_NO_ANSWER,
    AnswerCommand,
    ApprovalAnswer,
    answer_command,
    approval_question,
    classify_approval_answer,
    is_call_only,
    is_recognition_artifact,
    is_stop_command,
    notice_for_error,
    source_name,
    sources_notice,
    starts_with_call_name,
)
from harness.messages import SourceRef

_NAME = "프라이데이"


@pytest.mark.parametrize(
    "text",
    ["그만", "그만!", " 취소. ", "프라이데이 정지", "프라이데이, 그만해 줘.", "멈춰 줘", "스톱"],
)
def test_short_stop_phrases_are_stop_commands(text: str) -> None:
    assert is_stop_command(text, call_name=_NAME)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "프라이데이",
        "알람 취소해 줘",
        "그만두는 방법을 알려 줘",
        "음악 정지하고 불 꺼 줘",
        "취소 수수료가 얼마야?",
    ],
)
def test_sentences_that_only_mention_stopping_go_to_the_model(text: str) -> None:
    assert not is_stop_command(text, call_name=_NAME)


@pytest.mark.parametrize(
    "text", ["프라이데이", "프라이데이?", " 프라이데이. ", "프라이데이, 프라이데이"]
)
def test_only_the_call_name_is_a_call(text: str) -> None:
    assert is_call_only(text, call_name=_NAME)


@pytest.mark.parametrize(
    "text",
    [
        "시청해주셔서 감사합니다.",
        "오늘도 시청해 주셔서 감사합니다!",
        "영상 끝까지 시청해주셔서 감사합니다",
        "구독과 좋아요 부탁드립니다.",
        "구독, 좋아요, 알림설정까지 꼭 부탁드려요",
        "다음 영상에서 만나요.",
        "시청해주셔서 감사합니다. 다음 영상에서 만나요.",
        "한글자막 by 한효정",
        "MBC 뉴스 이덕영입니다.",
        "Thanks for watching!",
        "Thank you for watching.",
        "Please subscribe to my channel.",
        "(음악)",
        "[박수]",
        "...",
        "♪",
        "프라이데이, 시청해 주셔서 감사합니다.",
    ],
)
def test_words_whisper_makes_up_from_noise_are_artifacts(text: str) -> None:
    assert is_recognition_artifact(text, call_name=_NAME)


@pytest.mark.parametrize(
    "text",
    [
        "프라이데이",
        "프라이데이.",
        "감사합니다",
        "네",
        "고마워",
        "음악",
        "음악 틀어 줘",
        "구독과 좋아요 누르는 법 알려 줘",
        "유튜브에서 구독한 채널 보여 줘",
        "이 영상 자막 제공해 주는 사이트 찾아 줘",
        "MBC 뉴스 틀어 줘",
        "다음 영상 틀어 줘",
        "시청 기록 지워 줘",
        "프라이데이, 오늘 날씨 어때?",
        "subscribe 버튼 눌러 줘",
    ],
)
def test_real_requests_are_not_artifacts(text: str) -> None:
    assert not is_recognition_artifact(text, call_name=_NAME)


def test_call_name_at_the_front_is_noticed() -> None:
    assert starts_with_call_name("프라이데이, 시청해 주셔서 감사합니다.", call_name=_NAME)
    assert not starts_with_call_name("시청해 주셔서 감사합니다.", call_name=_NAME)
    assert not starts_with_call_name("오늘 프라이데이 켰어", call_name=_NAME)


@pytest.mark.parametrize("text", ["", "...", "프라이데이 불 켜 줘", "오늘 날씨 어때?", "프라이"])
def test_anything_more_than_the_call_name_is_not_a_call(text: str) -> None:
    assert not is_call_only(text, call_name=_NAME)


def test_call_follows_the_configured_call_name() -> None:
    assert is_call_only("Friday!", call_name="friday")
    assert not is_call_only("프라이데이", call_name="금요일")


def test_stop_command_follows_the_configured_call_name() -> None:
    assert is_stop_command("금요일, 그만", call_name="금요일")
    assert not is_stop_command("금요일, 그만", call_name=_NAME)


@pytest.mark.parametrize(
    "text",
    [
        "다시 말해 줘",
        "프라이데이, 다시 말해 줘.",
        "한 번 더 말해 줘",
        "방금 뭐라고 했어?",
        "뭐라고?",
    ],
)
def test_short_repeat_phrases_ask_for_the_last_answer_again(text: str) -> None:
    assert answer_command(text, call_name=_NAME) is AnswerCommand.REPEAT


@pytest.mark.parametrize(
    "text",
    ["계속해", "계속해 줘.", "프라이데이 계속", "이어서 말해 줘", "마저 말해 줘"],
)
def test_short_continue_phrases_ask_to_resume(text: str) -> None:
    assert answer_command(text, call_name=_NAME) is AnswerCommand.CONTINUE


@pytest.mark.parametrize(
    "text",
    [
        "",
        "더 자세히",
        "짧게",
        "그 메일 다시 말해 줘",
        "음악 계속 틀어 줘",
        "다시 말해 달라고 하면 어떻게 돼?",
        "계속해서 비가 온대?",
    ],
)
def test_other_sentences_are_not_answer_commands(text: str) -> None:
    assert answer_command(text, call_name=_NAME) is None


def test_yielding_the_gpu_is_explained_in_its_own_words() -> None:
    yielded = notice_for_error("gpu_yielded")

    assert "양보" in yielded
    assert yielded in FIXED_NOTICES
    # 최소 모드에서는 말을 알아듣지도 못하므로 그 안내로 말합니다.
    assert notice_for_error("gpu_yielded", is_minimal_mode=True) == NOTICE_MINIMAL_MODE


def test_unknown_error_codes_get_the_general_notice() -> None:
    assert notice_for_error("slot_empty") != NOTICE_NO_ANSWER
    assert notice_for_error("something_new") == NOTICE_NO_ANSWER


# ── 승인의 대답 ───────────────────────────────────────────────


def _classify(text: str, *, is_strict: bool) -> ApprovalAnswer:
    return classify_approval_answer(text, call_name=_NAME, is_strict=is_strict)


@pytest.mark.parametrize(
    "text",
    [
        "네",
        "네.",
        "예",
        "응",
        "네, 진행해 줘",
        "응 지워 줘",
        "그래",
        "승인합니다",
        "프라이데이, 네",
        "Yes",
    ],
)
def test_plain_approvals_are_accepted_at_every_grade(text: str) -> None:
    assert _classify(text, is_strict=True) is ApprovalAnswer.APPROVE
    assert _classify(text, is_strict=False) is ApprovalAnswer.APPROVE


@pytest.mark.parametrize(
    "text",
    [
        "아니요",
        "아니",
        "아닙니다",
        "아뇨, 하지 마",
        "안 돼",
        "취소",
        "그만",
        "네, 아니 잠깐만",
        "응 아니야",
        "하지 않아도 돼",
        "No",
    ],
)
def test_anything_that_sounds_like_refusal_is_a_denial(text: str) -> None:
    assert _classify(text, is_strict=True) is ApprovalAnswer.DENY
    assert _classify(text, is_strict=False) is ApprovalAnswer.DENY


@pytest.mark.parametrize("text", ["네 꺼 줘", "응 닫아", "좋아", "해 줘", "부탁해"])
def test_short_answers_that_start_with_approval_pass_only_for_reversible_actions(
    text: str,
) -> None:
    assert _classify(text, is_strict=False) is ApprovalAnswer.APPROVE
    assert _classify(text, is_strict=True) is ApprovalAnswer.UNCLEAR


@pytest.mark.parametrize(
    "text",
    [
        "",
        "프라이데이",
        "음",
        "어 그게 뭐였더라",
        "네가 뭘 지운다고?",
        "예약해 줘",
        "오늘 날씨 좋아",
        "해 지는 시간 알려 줘",
        "네 그런데 그거 말고 다른 것도 같이 해 줄 수 있어",
    ],
)
def test_other_speech_is_never_taken_as_approval(text: str) -> None:
    assert _classify(text, is_strict=False) is ApprovalAnswer.UNCLEAR
    assert _classify(text, is_strict=True) is ApprovalAnswer.UNCLEAR


def test_approval_answer_follows_the_configured_call_name() -> None:
    answer = classify_approval_answer("금요일, 네", call_name="금요일", is_strict=True)
    assert answer is ApprovalAnswer.APPROVE


# ── 승인을 묻는 문구 ─────────────────────────────────────────


def test_question_names_the_action_and_the_target() -> None:
    question = approval_question("프로그램 강제 종료", "메모장", None, is_irreversible=False)

    assert (
        question == "확인이 필요한 동작입니다. 프로그램 강제 종료. 대상은 메모장. 진행하시겠습니까?"
    )


def test_question_says_an_irreversible_action_cannot_be_undone() -> None:
    question = approval_question("메일 보내기", "팀 전체", None, is_irreversible=True)

    assert "되돌릴 수 없는 동작입니다." in question


def test_question_does_not_repeat_what_the_impact_already_says() -> None:
    question = approval_question(
        "기억 지우기",
        "고양이 이름은 보리다",
        "지운 기억은 되돌릴 수 없습니다.",
        is_irreversible=True,
    )

    assert question.count("되돌릴 수 없") == 1
    assert question.endswith("진행하시겠습니까?")


def test_question_reads_only_the_start_of_a_long_target() -> None:
    question = approval_question("파일 지우기", "가" * 300, None, is_irreversible=True)

    assert "가" * 80 + " 등." in question
    assert "가" * 81 not in question


# ── 출처 안내(WB-01) ───────────────────────────────────────


@pytest.mark.parametrize(
    ("title", "url", "name"),
    [
        ("서울 날씨 - 기상청 날씨누리", "https://www.weather.go.kr/w/index.do", "기상청 날씨누리"),
        ("내일 한파 | 연합뉴스", "https://www.yna.co.kr/view/1", "연합뉴스"),
        # 제목에 사이트 이름이 없으면 주소의 사이트 이름을 말합니다.
        ("12월 첫 주 날씨 전망", "https://www.example.org/a/1", "example.org"),
        # 사이트 이름이라고 보기에 너무 길면 주소의 사이트 이름을 말합니다.
        ("전망 - " + "가" * 40, "https://blog.example.net/2", "blog.example.net"),
    ],
)
def test_source_is_spoken_by_its_site_name_never_by_its_address_path(
    title: str, url: str, name: str
) -> None:
    assert source_name(SourceRef(title=title, url=url)) == name


def test_sources_notice_names_a_few_and_counts_the_rest() -> None:
    sources = [
        SourceRef(title="서울 날씨 - 기상청", url="https://www.weather.go.kr/1"),
        SourceRef(title="주간 예보 - 기상청", url="https://www.weather.go.kr/2"),
        SourceRef(title="내일 한파 | 연합뉴스", url="https://www.yna.co.kr/1"),
        SourceRef(title="한파 대비", url="https://www.example.org/3"),
    ]

    # 같은 이름은 한 번만 말합니다.
    assert sources_notice(sources[:2]) == "출처는 기상청입니다."
    assert sources_notice(sources[:3]) == "출처는 기상청, 연합뉴스입니다."
    assert sources_notice(sources) == "출처는 기상청, 연합뉴스 외 1곳입니다."
