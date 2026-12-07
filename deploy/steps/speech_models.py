"""
@file speech_models.py
@description 설치(DEP-INST-01) — 호출어와 음성 인식이 쓰는 모델을 미리 내려받는 단계입니다(NF-21).
@module deploy.steps.speech_models

고를 수 있는 단계입니다. 받지 못해도 설치는 끝나고, 프라이데이가 처음 뜰 때 다시 받습니다.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from deploy.step import StepResult, StepStatus
from deploy.whisper_models import SpeechModelError, SpeechModelStore

_SKIP_HINT = (
    "받지 않고 넘어가려면 --skip speech-models를 붙입니다. 그러면 프라이데이가 처음 뜰 때 받습니다."
)


@dataclass(frozen=True)
class SpeechModelNeed:
    """
    미리 받아 둘 모델 하나.

    @param label: 화면에 보이는 쓰임새(호출어, 음성 인식)
    @param model: 모델의 이름(small 등)이나 모델이 든 폴더
    @param cache_dir: 내려받은 모델을 두는 폴더
    @param setting: 모델을 정하는 환경변수의 이름
    """

    label: str
    model: str
    cache_dir: Path
    setting: str

    @property
    def names_folder(self) -> bool:
        """모델의 이름 대신 폴더를 적어 둔 것인지. 폴더는 사용자가 직접 둔 것이라 받지 않습니다."""
        return Path(self.model).is_absolute() or Path(self.model).is_dir()

    @property
    def folder_exists(self) -> bool:
        """폴더로 적어 둔 모델이 그 자리에 있는지."""
        return Path(self.model).is_dir()

    @property
    def text(self) -> str:
        """화면에 보이는 한 마디."""
        return f"{self.label} {self.model}"


class SpeechModelsStep:
    """
    호출어와 음성 인식의 모델을 미리 받아 두는 단계.

    @param store: 모델을 찾고 내려받는 어댑터
    @param load_needs: `.env`에서 받아 둘 모델을 읽어 주는 함수
    @param say: 내려받기를 시작할 때 한 줄을 보이는 함수(오래 걸려서 먼저 알립니다)
    """

    id = "speech-models"
    title = "음성 모델(호출어, 음성 인식)"
    optional = True

    def __init__(
        self,
        *,
        store: SpeechModelStore,
        load_needs: Callable[[], Sequence[SpeechModelNeed]],
        say: Callable[[str], None] = lambda _message: None,
    ) -> None:
        self._store = store
        self._load_needs = load_needs
        self._say = say

    async def _is_ready(self, need: SpeechModelNeed) -> bool:
        """모델이 이미 있는지 봅니다."""
        if need.names_folder:
            return need.folder_exists
        return await self._store.find(need.model, need.cache_dir) is not None

    async def _missing(self) -> list[SpeechModelNeed]:
        """아직 없는 모델을 고릅니다."""
        return [need for need in self._load_needs() if not await self._is_ready(need)]

    def _ready_text(self) -> str:
        return ", ".join(need.text for need in self._load_needs())

    async def check(self) -> StepResult:
        """모델이 모두 받아져 있는지 봅니다. 인터넷을 쓰지 않습니다."""
        missing = await self._missing()
        if not missing:
            return StepResult(StepStatus.OK, self._ready_text())
        names = ", ".join(need.text for need in missing)
        return StepResult(
            StepStatus.ACTION,
            f"아직 받지 않은 모델이 있습니다: {names}",
            hints=("받아 두지 않으면 프라이데이가 처음 뜰 때 내려받고, 그때 인터넷이 필요합니다.",),
        )

    async def apply(self) -> StepResult:
        """없는 모델을 내려받습니다. 폴더로 적어 둔 모델은 대신 받지 않습니다."""
        received: list[str] = []
        problems: list[str] = []
        for need in await self._missing():
            # 폴더로 적어 둔 모델은 사용자가 그 자리에 두어야 합니다.
            if need.names_folder:
                problems.append(f"{need.setting}의 폴더가 없습니다: {need.model}")
                continue
            self._say(f"  {need.text} 모델을 내려받습니다. 몇 분 걸릴 수 있습니다.")
            try:
                await self._store.download(need.model, need.cache_dir)
            except SpeechModelError as error:
                problems.append(f"{need.text} 모델을 내려받지 못했습니다: {error}")
                continue
            received.append(need.text)

        if problems:
            return StepResult(
                StepStatus.ACTION,
                "\n".join(problems),
                hints=(
                    "인터넷에 닿는지 확인하고 설치를 다시 돌리면 남은 것만 받습니다.",
                    _SKIP_HINT,
                ),
            )
        return StepResult(StepStatus.DONE, f"내려받았습니다: {', '.join(received)}")
