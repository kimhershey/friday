"""
@file voice_turn_service.py
@description service 계층(SVC-VOICE-01, 03) — 사용자의 말 하나를 글로 바꾸고, 답을 만들어 음성으로 전합니다. 끼어들기와 정지도 여기서 처리합니다.
@module backend.app.services.voice_turn_service

호스트 에이전트가 넘기는 말(`voice.utterance.*`)을 받아 음성 인식에 이어서 보내고,
알아들은 글로 대화 서비스의 턴을 돌려 문장이 나오는 대로 말하기 서비스에 넘깁니다.
말하는 중이나 생각하는 중에 새 말이 시작되면 하던 답을 그만둡니다(VO-05).

"다시 말해 줘"에는 직전 답을 그대로 다시 들려주고, "계속해"에는 끊긴 답을 끊긴 곳부터 이어
말합니다(VR-13). 무엇을 말할지는 `answer_replay.py`가 정합니다.

긴 답은 끝까지 읽지 않습니다. 글 대답이 다 써진 뒤에, 읽을 글자 수가 정한 길이를 넘으면 모델이
한 번 더 줄인 말만 들려주고 답 전체는 화면에 둡니다. 무엇을 말할지는 `spoken_answer_service.py`가
정합니다.

도구를 쓰는 음성 명령은 먼저 말로 답하고 그 말을 다 들려준 뒤에 수행합니다(VR-21). 2·3등급은
대상과 동작을 말로 묻고, 그다음에 온 말을 승인의 대답으로 받습니다(VR-08). 대답을 기다리는
동안의 새 말은 하던 턴을 멈추지 않습니다.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import ExitStack, aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime

from backend.app.core.errors import ApiError
from backend.app.ports.speech_engines import SpeechEngineError, SpeechRecognizer
from backend.app.schemas.approvals import ApprovalView
from backend.app.schemas.conversations import (
    MAX_INPUT_CHARACTERS,
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    TurnRequestBody,
)
from backend.app.schemas.voice_status import EVENT_TURN, VoiceTurnPhase, VoiceTurnView
from backend.app.services.alarm_service import AlarmService
from backend.app.services.answer_replay import AnswerReplay, ShortenAnswer
from backend.app.services.approval_service import ApprovalService
from backend.app.services.conversation_service import (
    ConversationService,
    PreparedTurn,
    SpokenInput,
)
from backend.app.services.host_connection_service import HostConnection, HostConnectionService
from backend.app.services.operating_mode_reader import OperatingModeReader
from backend.app.services.speech_service import (
    ResumeSentence,
    Speech,
    SpeechOutcome,
    SpeechService,
)
from backend.app.services.spoken_answer_service import SpokenAnswerService, SpokenForm
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.turn_progress import TurnProgress
from backend.app.services.voice_phrases import (
    MAX_NOT_HEARD_REASKS,
    NOTICE_ANSWER_UNCLEAR,
    NOTICE_ANSWER_UNCLEAR_STRICT,
    NOTICE_MINIMAL_MODE,
    NOTICE_MORE_ON_SCREEN,
    NOTICE_NO_ANSWER,
    NOTICE_NOT_HEARD,
    NOTICE_NOT_HEARD_USE_SCREEN,
    NOTICE_NOTHING_TO_REPEAT,
    NOTICE_ON_SCREEN,
    NOTICE_PROCEEDING,
    NOTICE_WILL_CHECK,
    NOTICE_WILL_DO,
    AnswerCommand,
    ApprovalAnswer,
    answer_command,
    approval_question,
    classify_approval_answer,
    is_call_only,
    is_recognition_artifact,
    is_stop_command,
    notice_for_error,
    sources_notice,
    starts_with_call_name,
    still_working_notice,
    stop_notice,
)
from backend.app.services.voice_session_service import VoiceSessionService
from harness.messages import SourceRef, StopReport
from harness.parsing.speech_text import has_visual_content, speakable_text
from shared.config.settings import VoiceSettings
from shared.domain.operating_mode import OperatingMode
from shared.domain.tools import DecisionChannel, PermissionGrade
from shared.domain.voice import PCM_SAMPLE_BYTES, UtteranceOutcome, VoiceActivity
from shared.protocol.envelope import Envelope
from shared.protocol.host_link import (
    KIND_UTTERANCE_AUDIO,
    KIND_UTTERANCE_CANCEL,
    KIND_UTTERANCE_END,
    KIND_UTTERANCE_RESULT,
    KIND_UTTERANCE_START,
    KIND_VOICE_STOP,
    UtteranceAudio,
    UtteranceCancel,
    UtteranceEnd,
    UtteranceResult,
    UtteranceStart,
    VoiceStop,
)

logger = logging.getLogger(__name__)

# 답의 문장을 받아, 소리 내어 들려줄 모양(그대로이거나 줄인 말)을 정해 주는 함수.
type Shorten = Callable[[Sequence[str]], Awaitable[SpokenForm]]


class _SpokenAnswer:
    """
    답을 음성으로 전하는 쪽. 대화 서비스가 이것으로 실제로 소리 낸 데까지를 압니다(VR-19).

    답은 말하기 여러 개에 나눠 전할 수 있습니다. 도구를 수행하기 전에는 앞서 한 말을 다 들려준
    뒤에(`flush`) 다음 말하기로 넘어갑니다.

    긴 답을 줄여 말하게 되어 있으면(`shorten`) 답의 문장을 바로 말하지 않고 들고 있다가, 답을 다
    만들었을 때 그대로 말할지 줄여 말할지 정합니다.
    """

    def __init__(
        self,
        begin: Callable[[], Speech],
        *,
        shorten: Shorten | None = None,
        on_content_to_see: Callable[[], Awaitable[object]] | None = None,
    ) -> None:
        """
        @param begin: 이 답의 말하기 하나를 새로 시작하는 함수
        @param shorten: 답의 문장을 받아 들려줄 모양을 정하는 함수. 넘기지 않으면 문장을 받는 대로 말합니다.
        @param on_content_to_see: 답에 눈으로 봐야 할 내용이 있을 때 부르는 함수. 화면을 엽니다(UI-12).
        """
        self._begin = begin
        self._shorten = shorten
        self._on_content_to_see = on_content_to_see
        self._parts: list[Speech] = [begin()]
        # 기록에 남길 답의 글. 눈으로 봐야 할 내용이 있는지 가리는 데 씁니다.
        self._answer_parts: list[str] = []
        # 아직 말하지 않고 들고 있는 답의 문장. 답을 다 만들면 길이를 보고 어떻게 말할지 정합니다.
        self._held: list[str] = []
        # 답을 줄여서 말했을 때, 말한 문장. 줄이지 않았으면 비어 있습니다.
        self.shortened_sentences: tuple[str, ...] = ()
        # 모델이 답을 다 만들었는지. 그 뒤로는 재생이 끝나기만 기다립니다.
        self.is_generation_done = False

    @property
    def _speech(self) -> Speech:
        """지금 문장을 받고 있는 말하기."""
        return self._parts[-1]

    @property
    def has_spoken(self) -> bool:
        """이 턴에서 소리 낼 문장을 하나라도 받았는지."""
        is_holding_audible = any(speakable_text(sentence) for sentence in self._held)
        return is_holding_audible or any(part.has_audible_text for part in self._parts)

    @property
    def is_shortened(self) -> bool:
        """답을 글로 쓴 것보다 줄여서 말했는지. 그때 답 전체는 화면에만 있습니다."""
        return bool(self.shortened_sentences)

    def say(self, text: str, *, is_recorded: bool = True) -> None:
        """
        문장 하나를 말할 차례에 넣습니다.

        @param text: 말할 문장
        @param is_recorded: 답의 문장인지(대화 기록에 남길 글인지). 안내 문구는 False로 넣습니다.
        """
        if not is_recorded:
            # 안내는 들고 있던 답의 문장 뒤에 말합니다.
            self._release_held()
            self._speech.say(text, is_recorded=False)
            return
        self._answer_parts.append(text)
        # 긴 답을 줄여 말하게 되어 있으면, 답을 다 만들 때까지 들고 있습니다.
        if self._shorten is not None:
            self._held.append(text)
            return
        self._speech.say(text)

    def _release_held(self) -> None:
        """들고 있던 답의 문장을 그대로 말할 차례에 넣습니다."""
        held, self._held = self._held, []
        for sentence in held:
            self._speech.say(sentence)

    async def say_again(self, sentences: Sequence[ResumeSentence]) -> SpeechOutcome:
        """
        앞서 한 답의 문장을 다시 말하고, 재생이 끝날 때까지 기다립니다(VR-13).

        @param sentences: 말할 문장. 앞서 들려준 문장은 기록에 다시 남기지 않습니다.
        @returns: 말하기의 결과. 끊겼으면 어디서 끊겼는지가 들어 있습니다.
        """
        # 만들 답이 없으므로, 끼어들어도 이 일을 취소하지 않고 재생이 그치기만 기다립니다.
        self.is_generation_done = True
        for sentence in sentences:
            is_new = not sentence.is_heard_before
            self._speech.say(sentence.text, is_recorded=is_new, is_repeat=not is_new)
        self._speech.close()
        return await self._speech.wait()

    def resume(self) -> tuple[ResumeSentence, ...]:
        """끝까지 전하지 못했을 때, 끊긴 문장부터 남은 문장. 그 밖에는 비어 있습니다."""
        return self._speech.resume

    def discard_unsent(self) -> None:
        """아직 음성으로 만들지 않은 문장을 버립니다. 모델이 답을 처음부터 다시 만들 때 부릅니다."""
        self._held.clear()
        self._speech.discard_unsent()
        self._answer_parts.clear()

    async def flush(self) -> bool:
        """
        지금까지 넣은 문장을 끝까지 들려주고, 다음 문장을 받을 새 말하기를 엽니다.

        @returns: 끝까지 들려줬으면 True. 사용자가 끼어들었거나 연결이 끊겨 그쳤으면 False
        """
        # 수행하기 전에 하는 말은 짧으므로, 들고 있던 문장을 줄이지 않고 그대로 들려줍니다.
        self._release_held()
        speech = self._speech
        if speech.is_ended:
            return False
        # 들려줄 것이 없으면 쓰던 말하기를 그대로 씁니다.
        if not speech.has_audible_text:
            return True
        speech.close()
        outcome = await speech.wait()
        if not outcome.is_delivered:
            return False
        self._parts.append(self._begin())
        return True

    async def finish(self, *, has_answer: bool, sources: Sequence[SourceRef] = ()) -> bool:
        """
        답을 다 만들었을 때 불립니다. 재생이 끝날 때까지 기다립니다.

        @returns: 기록을 그대로 둬도 되면 True, 소리 낸 데까지로 줄여야 하면 False. 줄여서 말한 답은
            답 전체가 화면에 있으므로, 말이 도중에 끊겨도 기록을 줄이지 않습니다.
        """
        self.is_generation_done = True
        # 들고 있던 답을 그대로 말할지 줄여 말할지 정해 말할 차례에 넣습니다. 그 사이에 말하기가
        # 그쳤으면 들려준 것이 없으므로, 안내도 화면 열기도 하지 않습니다.
        if not await self._say_held():
            return False
        is_silent = not self._speech.has_audible_text
        has_hidden_text = any(part.has_hidden_text for part in self._parts)
        # 줄여서 말한 답은 읽지 않은 나머지가 화면에 있습니다.
        has_unread_content = self.is_shortened or has_visual_content("".join(self._answer_parts))
        # 소리 낼 것이 없으면 침묵하지 않고 안내를 말합니다(VR-01, VR-05).
        if is_silent:
            notice = NOTICE_ON_SCREEN if has_answer else NOTICE_NO_ANSWER
            self._speech.say(notice, is_recorded=False)
        elif sources:
            # 웹에서 찾아본 답이면 출처의 이름만 덧붙여 말합니다. 주소는 화면에 보입니다(WB-01).
            self._speech.say(sources_notice(sources), is_recorded=False)
        # 말은 했지만 읽지 않은 내용(코드, 표, 주소, 긴 목록)이 더 있으면 화면에 있다고 알립니다(VR-05).
        # 민감한 값을 읽지 않았을 때는 그 안내가 이미 화면을 보라고 말했습니다.
        if has_unread_content and not is_silent and not has_hidden_text:
            self._speech.say(NOTICE_MORE_ON_SCREEN, is_recorded=False)
        # 눈으로 봐야 할 내용이 있으면, 그렇게 고른 경우 화면을 열어 보여 줍니다(UI-12).
        has_content_to_see = has_answer and (is_silent or has_hidden_text or has_unread_content)
        if has_content_to_see and self._on_content_to_see is not None:
            await self._on_content_to_see()
        self._speech.close()
        outcome = await self._speech.wait()
        return outcome.is_delivered or self.is_shortened

    async def _say_held(self) -> bool:
        """
        들고 있던 답의 문장을 말할 차례에 넣습니다. 긴 답이면 모델이 한 번 더 줄인 말을 넣습니다.

        줄이는 사이에 말하기가 그치면(끼어들기, 정지, 연결 끊김) 기다리지 않고 그만둡니다.

        @returns: 말할 차례에 넣었으면 True. 줄이는 사이에 말하기가 그쳤으면 False
        """
        if self._shorten is None or not self._held:
            self._release_held()
            return True
        held, self._held = tuple(self._held), []

        # 1) 줄인 말을 기다립니다. 말하기가 먼저 그치면 줄이던 일을 그만둡니다.
        shortening = asyncio.ensure_future(self._shorten(held))
        ending = asyncio.ensure_future(self._speech.wait())
        try:
            await asyncio.wait({shortening, ending}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            ending.cancel()
            if not shortening.done():
                shortening.cancel()
        if self._speech.is_ended or shortening.cancelled():
            return False
        form = shortening.result()

        # 2) 그대로 말할 답은 기록에 남길 문장으로, 줄인 말은 기록과 따로 넣습니다. 줄인 말도
        #    끊기면 이어 말할 수 있게 합니다(VR-13).
        if not form.is_shortened:
            for sentence in form.sentences:
                self._speech.say(sentence)
            return True
        self.shortened_sentences = form.sentences
        for sentence in form.sentences:
            self._speech.say(sentence, is_recorded=False, is_repeat=True)
        return True

    def close(self) -> None:
        """더 말할 문장이 없음을 알립니다."""
        self._speech.close()

    def delivered_text(self) -> str:
        """지금까지 실제로 소리 낸 답의 글."""
        return "".join(part.spoken_text for part in self._parts)


@dataclass
class _Utterance:
    """
    받고 있거나 답하고 있는 말 하나.

    @param id: 호스트 에이전트가 붙인 식별 값
    @param sample_rate: 소리의 표본 주파수(Hz)
    @param max_bytes: 받아들이는 소리의 최대 크기
    """

    id: str
    sample_rate: int
    max_bytes: int
    chunks: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    received_bytes: int = 0
    is_ended: bool = False
    # 말이 끝난 뒤부터 첫 소리가 날 때까지 화면에 생각하는 중으로 보입니다.
    thinking: ExitStack = field(default_factory=ExitStack)
    delivery: _SpokenAnswer | None = None
    task: asyncio.Task[None] | None = None
    is_cancel_requested: bool = False
    # 이 말이 대답하는 승인의 물음. 보통의 말이면 None
    answers: "_ApprovalQuestion | None" = None
    # 이 말의 턴이 도구로 어디까지 했는지. 턴을 돌리기 시작하면 생깁니다.
    progress: TurnProgress | None = None
    # 이 말이 시작되면서 멈춘 턴의 진행. 멈춘 턴이 없으면 None
    interrupted: TurnProgress | None = None

    async def audio(self) -> AsyncIterator[bytes]:
        """받은 소리 조각을 말이 끝날 때까지 차례로 내줍니다."""
        while True:
            chunk = await self.chunks.get()
            if chunk is None:
                return
            yield chunk


@dataclass
class _ApprovalQuestion:
    """
    말로 물어 놓고 대답을 기다리는 승인 요청.

    @param approval: 대답을 기다리는 요청
    @param owner: 이 승인을 기다리며 멈춰 있는 턴의 말
    @param speech: 지금 묻고 있는 말하기. 대답이 시작되면 멈춥니다.
    @param reasks: 대답을 가려내지 못해 다시 물은 횟수
    """

    approval: ApprovalView
    owner: _Utterance
    speech: Speech | None = None
    reasks: int = 0

    @property
    def is_strict(self) -> bool:
        """승인의 말로만 이루어진 대답만 승인으로 볼지. 되돌릴 수 없는 동작이 그렇습니다."""
        return self.approval.grade >= PermissionGrade.IRREVERSIBLE


class _VoiceDialog:
    """음성 턴에서 도구를 수행하기 전에 사용자와 말을 주고받는 쪽. 도구 게이트웨이가 부릅니다."""

    def __init__(
        self, service: "VoiceTurnService", owner: _Utterance, delivery: _SpokenAnswer
    ) -> None:
        self._service = service
        self._owner = owner
        self._delivery = delivery

    async def ask(self, approval: ApprovalView) -> None:
        """승인을 말로 묻기 시작합니다. 대답은 그다음에 온 말로 받습니다(VR-08)."""
        # 앞서 한 말을 다 들려준 뒤에 묻습니다. 끼어들었으면 턴이 멈추는 중이라 묻지 않습니다.
        if not await self._delivery.flush():
            return
        self._service._ask_approval(self._owner, approval)

    def dismiss(self) -> None:
        """승인을 묻던 일을 거둡니다."""
        self._service._dismiss_approval(self._owner)

    async def before_action(self, grade: PermissionGrade, *, is_approved: bool) -> bool:
        """수행하기 전에 먼저 말하고, 그 말을 다 들려줄 때까지 기다립니다(VR-21)."""
        if is_approved:
            self._delivery.say(NOTICE_PROCEEDING, is_recorded=False)
        elif not self._delivery.has_spoken:
            # 모델이 먼저 한 말이 없으면 짧은 대답을 대신 합니다.
            notice = NOTICE_WILL_CHECK if grade is PermissionGrade.READ else NOTICE_WILL_DO
            self._delivery.say(notice, is_recorded=False)
        return await self._delivery.flush()

    def still_working(self, title: str) -> None:
        """수행이 길어지면 아직 하는 중이라고 말합니다(AG-02). 대화 기록에는 남기지 않습니다."""
        self._delivery.say(still_working_notice(title), is_recorded=False)


def _report_of(progress: TurnProgress | None) -> StopReport | None:
    """멈춘 턴이 도구로 어디까지 했는지 내줍니다. 멈춘 턴이 없거나 도구를 쓰지 않았으면 None입니다."""
    if progress is None:
        return None
    return progress.report()


class VoiceTurnService:
    """음성 턴 서비스. 호스트 에이전트가 하나뿐이므로 한 번에 말 하나만 다룹니다."""

    def __init__(
        self,
        *,
        host: HostConnectionService,
        voice: VoiceSessionService,
        speech: SpeechService,
        conversations: ConversationService,
        recognizer: SpeechRecognizer,
        stream: StatusStreamService,
        settings: VoiceSettings,
        approvals: ApprovalService | None = None,
        alarms: AlarmService | None = None,
        operating_mode: OperatingModeReader | None = None,
        spoken_answers: SpokenAnswerService | None = None,
        on_heard: Callable[[], None] | None = None,
        on_stopped: Callable[[], None] | None = None,
        on_content_to_see: Callable[[], Awaitable[object]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        @param host: 호스트 에이전트 연결. 말을 넘기는 메시지의 처리기를 여기에 등록합니다.
        @param voice: 생각하는 중임을 화면에 알리는 음성 세션 서비스
        @param speech: 말하기 서비스
        @param conversations: 대화 서비스
        @param recognizer: 음성 인식 어댑터
        @param stream: 음성 턴의 모습을 화면으로 넘기는 상태 전달 서비스
        @param settings: 음성 대화의 한도(환경변수에서 읽은 값)
        @param approvals: 승인 서비스. 넘기면 승인을 묻는 말에 음성으로 한 대답을 받습니다.
        @param alarms: 알람 서비스. 넘기면 울리는 알람에 한 대답("일어났어", "5분만 더")을 받습니다.
        @param operating_mode: 지금의 GPU 운영 모드를 읽는 함수. 넘기면 최소 모드에서 말을 알아듣지
            못하거나 답하지 못할 때 그 까닭을 말합니다(VR-02).
        @param spoken_answers: 긴 답을 말로 들려줄 짧은 모양으로 줄이는 서비스. 넘기지 않으면 답의
            문장을 나오는 대로 끝까지 말합니다.
        @param on_heard: 사용자가 말을 걸 때마다(멈춤 명령은 빼고) 부르는 함수. 듣지 못한 보고를 그 대답
            뒤에 다시 알리는 데 씁니다(VR-12).
        @param on_stopped: 사용자가 멈추라고 말할 때마다 부르는 함수. 그 말에 끊긴 보고를 다시 알리지
            않는 데 씁니다.
        @param on_content_to_see: 말로 한 답에 눈으로 봐야 할 내용(코드, 표, 주소, 긴 목록, 읽지 않은 값)이
            있을 때 부르는 함수. 화면 표시 서비스가 고른 대로 화면을 엽니다(UI-12).
        @param now: 지금 시각(UTC)을 주는 함수. 대답을 기다릴 남은 시간을 셉니다.
        """
        self._host = host
        self._voice = voice
        self._speech = speech
        self._conversations = conversations
        self._recognizer = recognizer
        self._stream = stream
        self._settings = settings
        self._approvals = approvals
        self._alarms = alarms
        self._operating_mode = operating_mode
        self._spoken_answers = spoken_answers
        self._on_heard = on_heard
        # 잇달아 알아듣지 못한 횟수. 알아들으면 0으로 돌아갑니다(VR-09).
        self._not_heard_count = 0
        self._on_stopped = on_stopped
        self._on_content_to_see = on_content_to_see
        self._now = now
        # 말로 전한 가장 최근의 답. "다시 말해 줘"와 "계속해"가 씁니다(VR-13).
        self._replay = AnswerReplay(conversations=conversations)
        self._current: _Utterance | None = None
        # 턴이 돌고 있는 말. 승인의 대답을 받는 동안에는 `_current`와 다릅니다.
        self._answering: _Utterance | None = None
        # 말로 물어 놓고 대답을 기다리는 승인 요청.
        self._question: _ApprovalQuestion | None = None
        # 묻던 말을 멈추는 일. 끝날 때까지 들고 있습니다.
        self._hushing: set[asyncio.Task[None]] = set()
        # 가장 늦게 시작한 말의 일. 다음 말은 이 일이 기록을 마친 뒤에 턴을 시작합니다.
        self._last_task: asyncio.Task[None] | None = None
        # 아직 끝나지 않은 말의 일. 뒤의 말이 먼저 끝날 수 있어(알아듣지 못한 말) 모두 들고 있습니다.
        self._running: set[asyncio.Task[None]] = set()

        host.router.register(KIND_UTTERANCE_START, UtteranceStart, self._on_start)
        host.router.register(KIND_UTTERANCE_AUDIO, UtteranceAudio, self._on_audio)
        host.router.register(KIND_UTTERANCE_END, UtteranceEnd, self._on_end)
        host.router.register(KIND_UTTERANCE_CANCEL, UtteranceCancel, self._on_cancel)
        host.router.register(KIND_VOICE_STOP, VoiceStop, self._on_stop)
        host.add_connection_listener(self._on_connection_changed)

    async def stop(self) -> None:
        """하던 답과 말하기를 멈춥니다(정지 단추, AG-03). 거기까지 말한 것은 기록에 남습니다."""
        await self._interrupt()

    async def drain(self) -> None:
        """하던 말의 일이 기록까지 마치기를 기다립니다. 앱을 끝낼 때와 테스트에서 씁니다."""
        running = [task for task in self._running if not task.done()]
        if running:
            await asyncio.wait(running)

    async def aclose(self) -> None:
        """하던 일을 모두 그만두고 끝나기를 기다립니다. 백엔드가 내려갈 때 부릅니다."""
        self._speech.close()
        if self._current is not None:
            self._cancel_unless_delivering(self._current)
        await self.drain()

    # ── 호스트 에이전트의 메시지 ───────────────────────────────

    async def _on_start(
        self, payload: UtteranceStart, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        question = self._question
        interrupted: TurnProgress | None = None
        if question is None:
            # 답하는 중에 새 말이 시작됐으면 끼어든 것입니다. 하던 답을 그만둡니다.
            if self._answering is not None:
                interrupted = self._answering.progress
            await self._interrupt()
        elif question.speech is not None:
            # 승인을 묻는 중의 말은 대답입니다. 하던 턴은 두고, 묻던 말만 멈춥니다.
            await self._speech.stop(question.speech)

        seconds = self._settings.max_utterance_seconds
        utterance = _Utterance(
            id=payload.utterance_id,
            sample_rate=payload.sample_rate,
            max_bytes=int(seconds * payload.sample_rate) * PCM_SAMPLE_BYTES,
            answers=question,
            interrupted=interrupted,
        )
        self._current = utterance
        utterance.task = asyncio.create_task(self._run(utterance, self._last_task))
        self._running.add(utterance.task)
        utterance.task.add_done_callback(self._running.discard)
        # 대답은 기다리던 턴보다 먼저 끝나므로, 다음 말이 기다릴 일로 삼지 않습니다.
        if question is None:
            self._last_task = utterance.task

    async def _on_audio(
        self, payload: UtteranceAudio, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is None:
            return
        # 너무 긴 말은 한도에서 끊고, 거기까지를 말 하나로 봅니다.
        if utterance.received_bytes + len(payload.audio) > utterance.max_bytes:
            logger.warning("말이 한도보다 길어 여기까지만 듣습니다")
            self._mark_ended(utterance)
            return
        utterance.received_bytes += len(payload.audio)
        utterance.chunks.put_nowait(payload.audio)

    async def _on_end(
        self, payload: UtteranceEnd, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is not None:
            self._mark_ended(utterance)

    async def _on_cancel(
        self, payload: UtteranceCancel, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        utterance = self._receiving(payload.utterance_id)
        if utterance is not None:
            self._cancel_unless_delivering(utterance)

    async def _on_stop(
        self, _payload: VoiceStop, _envelope: Envelope, _connection: HostConnection
    ) -> None:
        # 호스트 에이전트에서 긴급 정지를 눌렀습니다. 화면의 정지 단추와 같은 길로 멈춥니다(NF-11).
        await self.stop()

    def _on_connection_changed(self, _is_connected: bool) -> None:
        # 말을 넘기던 호스트 에이전트가 사라졌으므로 받던 말은 버립니다.
        # 답하던 중이었다면 말하기 서비스가 말하기를 끝내면서 이 일도 그만두게 합니다.
        if self._current is not None and not self._current.is_ended:
            self._cancel_unless_delivering(self._current)

    def _receiving(self, utterance_id: str) -> _Utterance | None:
        """그 식별 값의 말을 아직 받고 있으면 내줍니다. 지난 말의 메시지는 버립니다."""
        utterance = self._current
        if utterance is None or utterance.id != utterance_id or utterance.is_ended:
            return None
        return utterance

    def _mark_ended(self, utterance: _Utterance) -> None:
        """말이 끝났음을 적고, 이때부터 화면에 생각하는 중으로 보입니다."""
        utterance.is_ended = True
        utterance.thinking.enter_context(self._voice.activity(VoiceActivity.THINKING))
        utterance.chunks.put_nowait(None)

    # ── 끼어들기와 정지 ───────────────────────────────────────

    async def _interrupt(self) -> None:
        """하던 말하기를 멈추고, 답을 만들던 일을 그만둡니다."""
        # 말하기가 끝나면 그 말하기의 턴이 소리 낸 데까지를 기록하고 스스로 끝납니다.
        await self._speech.stop_all()
        if self._current is not None:
            self._cancel_unless_delivering(self._current)
        # 승인의 대답을 받던 중이면 `_current`는 대답이고, 멈출 턴은 따로 있습니다.
        if self._answering is not None:
            self._cancel_unless_delivering(self._answering)

    def _cancel_unless_delivering(self, utterance: _Utterance) -> None:
        """
        말 하나의 일을 그만두게 합니다. 한 번만 취소합니다.

        답을 다 만들고 재생이 끝나기만 기다리는 중이면 취소하지 않습니다. 말하기가 끝나면
        스스로 기록을 마치고 끝나기 때문입니다.
        """
        task = utterance.task
        if utterance.is_cancel_requested or task is None or task.done():
            return
        if utterance.delivery is not None and utterance.delivery.is_generation_done:
            return
        utterance.is_cancel_requested = True
        task.cancel()

    # ── 말 하나의 처리 ───────────────────────────────────────

    async def _run(self, utterance: _Utterance, previous: asyncio.Task[None] | None) -> None:
        """말 하나를 끝까지 다룹니다: 글로 바꾸고, 답을 만들어 말합니다."""
        try:
            if utterance.answers is None:
                await self._handle(utterance, previous)
            else:
                await self._handle_approval_answer(utterance, utterance.answers)
        except Exception:
            # 어떤 오류에도 침묵하지 않습니다(VR-01). 내부 오류 문구는 말하지 않습니다(VR-11).
            logger.exception("음성 턴을 끝까지 다루지 못했습니다")
            await self._say_notice(utterance, NOTICE_NO_ANSWER)
        finally:
            utterance.thinking.close()
            if self._current is utterance:
                self._current = None

    async def _handle(self, utterance: _Utterance, previous: asyncio.Task[None] | None) -> None:
        # 1) 말을 글로 바꿉니다. 소리는 말하는 도중에 이어서 음성 인식 서버로 갑니다.
        try:
            transcript = await self._recognizer.transcribe(
                utterance.audio(), sample_rate=utterance.sample_rate
            )
        except SpeechEngineError as error:
            logger.warning("말을 글로 바꾸지 못했습니다: %s", error)
            await self._reply(utterance, UtteranceOutcome.ACCEPTED)
            # 최소 모드에서는 음성 인식 서버가 내려가 있습니다. 못 들은 까닭을 모드로 말합니다(VR-02).
            notice = (
                NOTICE_MINIMAL_MODE if await self._is_minimal_mode() else self._not_heard_notice()
            )
            await self._say_notice(utterance, notice)
            return

        # 2) 잡음이나 빈 인식은 입력으로 세지 않습니다(VR-01).
        text = transcript.text.strip()[:MAX_INPUT_CHARACTERS]
        if not text:
            await self._reply(utterance, UtteranceOutcome.IGNORED)
            return

        # 음성 인식이 잡음에서 지어낸 글(영상 자막의 끝인사, "(음악)" 따위)도 입력으로 세지 않습니다.
        # 부르는 이름 뒤에 그런 글만 붙어 있으면 부르기만 한 것으로 봅니다.
        call_name = self._settings.call_name
        if is_recognition_artifact(text, call_name=call_name):
            logger.info("음성 인식이 지어낸 글로 보아 입력으로 세지 않았습니다(%d자)", len(text))
            was_called = starts_with_call_name(text, call_name=call_name)
            outcome = UtteranceOutcome.CALLED if was_called else UtteranceOutcome.IGNORED
            await self._reply(utterance, outcome)
            return

        # 3) 부르는 이름만 했으면 모델에 넘기지 않습니다. 에이전트가 응답음을 내고 이어서 듣습니다.
        if is_call_only(text, call_name=call_name):
            await self._reply(utterance, UtteranceOutcome.CALLED)
            return
        await self._reply(utterance, UtteranceOutcome.ACCEPTED)
        self._not_heard_count = 0
        self._note_heard(text)

        # 4) 울리는 알람에 한 대답("일어났어", "5분만 더")은 대화로 넘기지 않고 바로 따릅니다(SC-02).
        #    "그만"도 알람이 울리는 동안에는 알람을 끄라는 말이므로 멈춤 명령보다 먼저 봅니다.
        if self._alarms is not None:
            alarm_notice = await self._alarms.answer_by_voice(text)
            if alarm_notice is not None:
                await self._say_notice(utterance, alarm_notice)
                return

        # 5) 멈춤 명령은 대화로 넘기지 않습니다. 하던 답은 말이 시작될 때 이미 멈췄습니다(VR-21).
        #    방금 멈춘 턴이 도구를 썼으면 어디까지 했는지도 말합니다(AG-03).
        if is_stop_command(text, call_name=self._settings.call_name):
            await self._say_notice(utterance, stop_notice(_report_of(utterance.interrupted)))
            return

        # 6) 앞선 말의 턴이 기록을 마친 뒤에 답을 만듭니다. 대화의 순서가 섞이지 않게 합니다.
        if previous is not None and not previous.done():
            await asyncio.wait([previous])

        # 7) "다시 말해 줘"와 "계속해"는 앞서 한 답을 다시 들려줍니다(VR-13). 이어 말할 것이 없는
        #    "계속해"는 보통의 말처럼 모델에 넘깁니다.
        command = answer_command(text, call_name=self._settings.call_name)
        if command is not None and await self._say_again(utterance, command):
            return
        await self._answer(utterance, text, transcript.confidence)

    def _not_heard_notice(self) -> str:
        """
        알아듣지 못했을 때 할 말을 고릅니다. 두 번 다시 물어도 못 들었으면 화면에 글로 적어 달라고 합니다(VR-09).

        @returns: 다시 말해 달라는 말이거나, 화면 입력을 안내하는 말
        """
        self._not_heard_count += 1
        if self._not_heard_count > MAX_NOT_HEARD_REASKS:
            return NOTICE_NOT_HEARD_USE_SCREEN
        return NOTICE_NOT_HEARD

    def _note_heard(self, text: str) -> None:
        """
        사용자가 말을 걸었다고 알립니다. 듣지 못한 보고가 있으면 이 대답이 끝난 뒤에 다시 알립니다(VR-12).
        멈추라는 말이면, 그 말에 끊긴 보고를 다시 알리지 않게 따로 알립니다.

        @param text: 알아들은 말
        """
        is_stop = is_stop_command(text, call_name=self._settings.call_name)
        listener = self._on_stopped if is_stop else self._on_heard
        if listener is not None:
            listener()

    async def _say_again(self, utterance: _Utterance, command: AnswerCommand) -> bool:
        """
        앞서 한 답을 다시 들려주거나 끊긴 곳부터 이어 말합니다.

        @param utterance: 명령으로 알아들은 말
        @param command: 다시 듣기인지 이어 듣기인지
        @returns: 여기서 다뤘으면 True. 모델에 넘겨야 하면 False
        """
        sentences = await self._replay.plan(command, shorten=self._replay_shortener())
        if sentences is None:
            return False
        if not sentences:
            await self._say_notice(utterance, NOTICE_NOTHING_TO_REPEAT)
            return True

        # 다시 말한 데까지를 적고, 끊긴 답을 더 들려줬으면 화면이 고친 기록을 다시 읽게 알립니다.
        delivery = _SpokenAnswer(lambda: self._begin_speech(utterance))
        utterance.delivery = delivery
        outcome = await delivery.say_again(sentences)
        restored = await self._replay.settle(outcome)
        if restored is not None:
            self._publish(
                restored.conversation_id,
                restored.turn_index,
                VoiceTurnPhase.DONE,
                restored.question,
                restored.text,
            )
        return True

    async def _answer(self, utterance: _Utterance, text: str, confidence: float | None) -> None:
        """알아들은 말로 턴을 돌리고, 답의 문장이 나오는 대로 말합니다."""
        # 말로 온 입력은 가장 최근에 쓴 대화에 이어 붙입니다(VO-10).
        try:
            conversation_id = await self._conversations.latest_or_new_conversation_id()
            turn = await self._conversations.prepare_turn(
                conversation_id,
                TurnRequestBody(text=text),
                spoken=SpokenInput(stt_confidence=confidence),
            )
        except ApiError as error:
            logger.info("음성 턴을 시작하지 못했습니다: %s", error.code)
            notice = notice_for_error(error.code, is_minimal_mode=await self._is_minimal_mode())
            await self._say_notice(utterance, notice)
            return

        delivery = _SpokenAnswer(
            lambda: self._begin_speech(utterance),
            shorten=self._shortener(turn, text),
            on_content_to_see=self._on_content_to_see,
        )
        dialog = _VoiceDialog(self, utterance, delivery)
        progress = TurnProgress()
        utterance.delivery = delivery
        utterance.progress = progress
        self._answering = utterance
        answer_parts: list[str] = []
        self._publish(conversation_id, turn.turn_index, VoiceTurnPhase.HEARD, text, "")
        try:
            events = self._conversations.run_turn(
                turn, delivery=delivery, dialog=dialog, progress=progress
            )
            async with aclosing(events) as stream:
                async for event in stream:
                    if isinstance(event, AnswerDeltaEvent):
                        delivery.say(event.text)
                        answer_parts.append(event.text)
                    elif isinstance(event, AnswerRestartedEvent):
                        # 모델이 답을 처음부터 다시 만듭니다. 아직 소리 내지 않은 문장은 버립니다.
                        delivery.discard_unsent()
                        answer_parts.clear()
                    else:
                        continue
                    self._publish(
                        conversation_id,
                        turn.turn_index,
                        VoiceTurnPhase.ANSWERING,
                        text,
                        "".join(answer_parts),
                    )
            # 대화 서비스가 턴을 돌리지 못하고 끝냈으면(답하는 중인 대화) 안내를 대신 말합니다.
            if not delivery.is_generation_done:
                await delivery.finish(has_answer=False)
        finally:
            delivery.close()
            if self._answering is utterance:
                self._answering = None
            # 답을 다 만든 뒤에 끊겼을 때만 남은 문장을 압니다. 그때만 "계속해"로 이어 말합니다.
            self._replay.remember(
                conversation_id=conversation_id,
                turn_index=turn.turn_index,
                question=text,
                text="".join(answer_parts),
                heard_text=delivery.delivered_text(),
                resume=delivery.resume() if delivery.is_generation_done else (),
                spoken=delivery.shortened_sentences,
            )
            self._publish(
                conversation_id, turn.turn_index, VoiceTurnPhase.DONE, text, "".join(answer_parts)
            )

    def _shortener(self, turn: PreparedTurn, question: str) -> Shorten | None:
        """
        이 턴의 답을 들려줄 모양으로 줄이는 함수를 만듭니다. 줄이는 일은 답을 만든 자리의 모델이 합니다.

        @param turn: 답을 만들 턴
        @param question: 사용자가 한 말
        @returns: 줄이는 함수. 긴 답을 줄여 말하게 되어 있지 않으면 None
        """
        spoken_answers = self._spoken_answers
        if spoken_answers is None or not spoken_answers.is_enabled:
            return None
        summarizer = turn.runtime.spoken_summarizer

        def shorten(sentences: Sequence[str]) -> Awaitable[SpokenForm]:
            return spoken_answers.shorten(sentences, question=question, summarizer=summarizer)

        return shorten

    def _replay_shortener(self) -> ShortenAnswer | None:
        """
        다시 들려줄 답을 줄이는 함수를 만듭니다. 줄이는 일은 대화 자리의 모델이 합니다.

        @returns: 줄이는 함수. 긴 답을 줄여 말하게 되어 있지 않으면 None
        """
        spoken_answers = self._spoken_answers
        if spoken_answers is None or not spoken_answers.is_enabled:
            return None

        async def shorten(question: str, sentences: Sequence[str]) -> SpokenForm:
            summarizer = await self._conversations.spoken_summarizer()
            return await spoken_answers.shorten(sentences, question=question, summarizer=summarizer)

        return shorten

    # ── 승인을 말로 묻고 대답 받기 ─────────────────────────────

    def _ask_approval(self, owner: _Utterance, approval: ApprovalView) -> None:
        """승인을 말로 묻고, 그다음에 오는 말을 대답으로 받기 시작합니다."""
        text = approval_question(
            approval.title,
            approval.target,
            approval.impact,
            is_irreversible=approval.grade >= PermissionGrade.IRREVERSIBLE,
        )
        question = _ApprovalQuestion(approval=approval, owner=owner)
        self._question = question
        question.speech = self._say_aside(question, text)

    def _dismiss_approval(self, owner: _Utterance) -> None:
        """대답을 받았거나 기다리기를 그만뒀습니다. 묻던 말은 거둡니다."""
        question = self._question
        if question is None or question.owner is not owner:
            return
        self._question = None
        if question.speech is not None and not question.speech.is_ended:
            # 화면에서 대답했거나 시간이 다 됐는데 아직 묻는 중이면 그 말을 멈춥니다.
            task = asyncio.create_task(self._speech.stop(question.speech))
            self._hushing.add(task)
            task.add_done_callback(self._hushing.discard)

    def _say_aside(self, question: _ApprovalQuestion, text: str) -> Speech:
        """
        턴의 답과 따로, 승인을 묻는 말을 합니다. 이 말이 끊겨도 턴은 멈추지 않습니다.

        다 들려준 뒤에는 대답을 기다릴 남은 시간만큼 호출어 없이 듣게 합니다.
        """
        left_seconds = (question.approval.expires_at - self._now()).total_seconds()
        speech = self._speech.begin(follow_up_seconds=max(left_seconds, 0.0))
        speech.say(text, is_recorded=False)
        speech.close()
        return speech

    async def _handle_approval_answer(
        self, utterance: _Utterance, question: _ApprovalQuestion
    ) -> None:
        """승인을 묻는 말에 한 대답을 글로 바꿔 승인, 거부, 다시 묻기 가운데 하나로 다룹니다."""
        # 1) 대답을 글로 바꿉니다. 알아듣지 못했으면 다시 묻습니다.
        try:
            transcript = await self._recognizer.transcribe(
                utterance.audio(), sample_rate=utterance.sample_rate
            )
        except SpeechEngineError as error:
            logger.warning("승인의 대답을 글로 바꾸지 못했습니다: %s", error)
            await self._reply(utterance, UtteranceOutcome.ACCEPTED)
            self._ask_again(question)
            return
        text = transcript.text.strip()[:MAX_INPUT_CHARACTERS]
        if not text:
            await self._reply(utterance, UtteranceOutcome.IGNORED)
            return
        await self._reply(utterance, UtteranceOutcome.ACCEPTED)

        # 2) 그 사이에 화면에서 대답했거나 시간이 다 됐으면 이 말은 버립니다.
        if self._question is not question or self._approvals is None:
            return

        # 3) 멈춤 명령은 대답이 아니라 턴을 멈추라는 말입니다. 수행하지 않고 멈춥니다(AG-03).
        if is_stop_command(text, call_name=self._settings.call_name):
            self._cancel_unless_delivering(question.owner)
            await self._say_notice(utterance, stop_notice(_report_of(question.owner.progress)))
            return

        # 4) 승인인지 거부인지 가려냅니다. 되돌릴 수 없는 동작은 확신이 낮은 승인을 받지 않습니다.
        answer = classify_approval_answer(
            text, call_name=self._settings.call_name, is_strict=question.is_strict
        )
        confidence = transcript.confidence
        is_unsure = confidence is not None and confidence < self._settings.approval_min_confidence
        if answer is ApprovalAnswer.APPROVE and question.is_strict and is_unsure:
            answer = ApprovalAnswer.UNCLEAR
        if answer is ApprovalAnswer.UNCLEAR:
            self._ask_again(question)
            return

        # 5) 대답을 승인 서비스에 넘깁니다. 기다리던 턴이 이어서 수행하거나 그만둡니다.
        try:
            await self._approvals.decide(
                question.approval.id,
                is_approved=answer is ApprovalAnswer.APPROVE,
                via=DecisionChannel.VOICE,
            )
        except ApiError as error:
            logger.info("승인의 대답이 늦었습니다: %s", error.code)

    def _ask_again(self, question: _ApprovalQuestion) -> None:
        """대답을 가려내지 못해 다시 묻습니다. 정한 횟수를 넘으면 말없이 기다립니다."""
        if self._question is not question:
            return
        if question.reasks >= self._settings.approval_reask_limit:
            return
        question.reasks += 1
        notice = NOTICE_ANSWER_UNCLEAR_STRICT if question.is_strict else NOTICE_ANSWER_UNCLEAR
        question.speech = self._say_aside(question, notice)

    async def _is_minimal_mode(self) -> bool:
        """지금이 대화 모델과 음성 서버를 내려 둔 최소 모드인지 봅니다."""
        if self._operating_mode is None:
            return False
        return await self._operating_mode() is OperatingMode.MINIMAL

    async def _say_notice(self, utterance: _Utterance, text: str) -> None:
        """답 대신 안내 문구를 말합니다. 대화 기록에는 남기지 않습니다."""
        speech = self._begin_speech(utterance)
        speech.say(text, is_recorded=False)
        speech.close()
        await speech.wait()

    def _begin_speech(self, utterance: _Utterance) -> Speech:
        """이 말의 답을 전할 말하기를 시작합니다."""
        return self._speech.begin(
            # 첫 소리가 나면 생각하는 중을 거둡니다. 말하는 중은 말하기 서비스가 보입니다.
            on_started=utterance.thinking.close,
            on_interrupted=lambda: self._cancel_unless_delivering(utterance),
        )

    async def _reply(self, utterance: _Utterance, outcome: UtteranceOutcome) -> None:
        """말을 어떻게 다뤘는지 호스트 에이전트에 알립니다."""
        result = UtteranceResult(utterance_id=utterance.id, outcome=outcome)
        await self._host.send(KIND_UTTERANCE_RESULT, result)

    def _publish(
        self,
        conversation_id: uuid.UUID,
        turn_index: int,
        phase: VoiceTurnPhase,
        user_text: str,
        answer_text: str,
    ) -> None:
        """음성 턴의 지금 모습을 화면에 알립니다. 지나간 모습은 남기지 않습니다."""
        view = VoiceTurnView(
            conversation_id=conversation_id,
            turn_index=turn_index,
            phase=phase,
            user_text=user_text,
            answer_text=answer_text,
        )
        self._stream.publish(EVENT_TURN, view, keep=False)
