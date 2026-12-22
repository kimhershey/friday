"""
@file support.py
@description 하네스 테스트가 함께 쓰는 준비물 — 시험용 프로필, 실행 명세, 턴 실행기 조립입니다.
@module harness.tests.support
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from harness.context.assembler import ContextAssembler, TurnInput
from harness.context.situation import InputChannel, Situation
from harness.context.tokens import HeuristicTokenCounter
from harness.engines.profile import ContextLength, ModelProfile, ToolDelivery
from harness.engines.scripted import Script, ScriptedEngine
from harness.loop.tools import NullToolProvider, ToolProvider
from harness.loop.trace import InMemoryInputRecordSink, InMemoryTraceSink
from harness.loop.turn_runner import TurnRunner
from harness.messages import Message, Source
from harness.prompts.loader import SystemPrompt
from harness.spec import ContextBudget, LoopLimits, RunSpec, ToolSettings

FIXED_NOW = datetime(2026, 11, 26, 12, 14, tzinfo=UTC)
SYSTEM_PROMPT = SystemPrompt(text="당신은 프라이데이입니다.", pieces=(("identity", "v1"),))


def make_profile(**changes: object) -> ModelProfile:
    """시험용 프로필을 만듭니다. 바꿀 항목만 넘깁니다."""
    base: dict[str, object] = {
        "id": "test-model",
        "display_name": "시험 모델",
        "context": ContextLength(maximum=32768, operating=32768),
        "tool_delivery": ToolDelivery.ENGINE,
    }
    base.update(changes)
    return ModelProfile.model_validate(base)


def make_spec(
    *,
    context: ContextBudget | None = None,
    limits: LoopLimits | None = None,
    tools_bundle: str = "none",
) -> RunSpec:
    """시험용 실행 명세를 만듭니다."""
    return RunSpec(
        slot="chat_main",
        version=1,
        prompt_pieces={"identity": "v1"},
        context=context if context is not None else ContextBudget(),
        limits=limits if limits is not None else LoopLimits(),
        tools=ToolSettings(bundle=tools_bundle),
    )


def make_situation(channel: InputChannel = InputChannel.SCREEN) -> Situation:
    """시험용 상황 정보를 만듭니다."""
    return Situation(now=FIXED_NOW, timezone="Asia/Seoul", channel=channel)


def make_assembler(
    spec: RunSpec | None = None, profile: ModelProfile | None = None
) -> ContextAssembler:
    """시험용 컨텍스트 조립기를 만듭니다."""
    return ContextAssembler(
        spec=spec if spec is not None else make_spec(),
        profile=profile if profile is not None else make_profile(),
        system_prompt=SYSTEM_PROMPT,
        counter=HeuristicTokenCounter(),
    )


def make_input(
    assembler: ContextAssembler,
    text: str,
    *,
    turn_index: int = 0,
    source: Source = Source.SCREEN,
) -> Message:
    """사용자의 말 하나를 이번 입력 메시지로 만듭니다. 기본은 화면에 글로 적은 말입니다."""
    turn_input = TurnInput(text=text, situation=make_situation(), source=source)
    return assembler.build_input_message(turn_input, turn_index=turn_index, created_at=FIXED_NOW)


class FakeClock:
    """부를 때마다 정한 만큼 흐르는 시계."""

    def __init__(self, step_seconds: float = 0.0) -> None:
        self._now = 0.0
        self._step = step_seconds

    def __call__(self) -> float:
        current = self._now
        self._now += self._step
        return current


class RunnerKit:
    """턴 실행기와 그 둘레의 시험용 부품 묶음."""

    def __init__(
        self,
        scripts: Sequence[Script],
        *,
        spec: RunSpec | None = None,
        profile: ModelProfile | None = None,
        tools: ToolProvider | None = None,
        clock: FakeClock | None = None,
        engine: ScriptedEngine | None = None,
    ) -> None:
        self.spec = spec if spec is not None else make_spec()
        self.profile = profile if profile is not None else make_profile()
        self.engine = engine if engine is not None else ScriptedEngine(self.profile, scripts)
        self.assembler = make_assembler(self.spec, self.profile)
        self.sink = InMemoryTraceSink()
        self.inputs = InMemoryInputRecordSink()
        self.sleeps: list[float] = []
        self.runner = TurnRunner(
            slot="chat_main",
            engine=self.engine,
            spec=self.spec,
            system_prompt=SYSTEM_PROMPT,
            assembler=self.assembler,
            tools=tools if tools is not None else NullToolProvider(),
            trace_sink=self.sink,
            input_sink=self.inputs,
            clock=clock if clock is not None else FakeClock(),
            now=lambda: FIXED_NOW,
            sleep=self._note_sleep,
        )

    async def _note_sleep(self, seconds: float) -> None:
        """기다리지 않고, 기다리라고 한 시간만 적어 둡니다."""
        self.sleeps.append(seconds)
