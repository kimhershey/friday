"""
@file voice_model.py
@description 설치(DEP-INST-01) — 내장 음성(Supertonic 3)의 모델을 받아 두는 단계입니다.
@module deploy.steps.voice_model

고를 수 있는 단계입니다. 설치 파일로 설치한 프라이데이에는 모델이 함께 담겨 있어 이 단계가 받을 것이 없습니다.
저장소를 받아 그대로 돌릴 때는 여기서 받아 두어야 내장 음성으로 말합니다. 받지 못하면 Windows에서는
Windows의 한국어 음성으로 대신 말하고, 그 밖의 운영체제에서는 글로만 답합니다.
"""

from collections.abc import Callable

from deploy.step import StepResult, StepStatus
from deploy.tts_model import BuiltinVoiceModelError, BuiltinVoiceModelStore
from shared.config.settings import BUILTIN_VOICE_NAME, TtsEngineSettings

_SKIP_HINT = "받지 않고 넘어가려면 --skip voice-model을 붙입니다."


class VoiceModelStep:
    """
    내장 음성의 모델을 받아 두는 단계.

    @param store: 모델을 받아 두는 어댑터
    @param load_settings: `.env`에서 음성 합성의 설정을 읽어 주는 함수
    @param say: 내려받기를 시작할 때 한 줄을 보이는 함수(오래 걸려서 먼저 알립니다)
    """

    id = "voice-model"
    title = f"내장 음성의 모델({BUILTIN_VOICE_NAME})"
    optional = True

    def __init__(
        self,
        *,
        store: BuiltinVoiceModelStore,
        load_settings: Callable[[], TtsEngineSettings],
        say: Callable[[str], None] = lambda _message: None,
    ) -> None:
        self._store = store
        self._load_settings = load_settings
        self._say = say

    async def check(self) -> StepResult:
        """모델이 받아져 있는지 봅니다. 인터넷을 쓰지 않습니다."""
        settings = self._load_settings()
        # 내장 음성을 쓰지 않는 설정이면 받을 까닭이 없습니다.
        if not settings.builtin_voice:
            return StepResult(
                StepStatus.SKIPPED, "내장 음성을 쓰지 않게 되어 있습니다(FRIDAY_TTS_BUILTIN_VOICE)."
            )
        if settings.is_configured:
            return StepResult(
                StepStatus.SKIPPED, "CosyVoice가 설정되어 있어 내장 음성을 쓰지 않습니다."
            )

        model = settings.builtin_model_path
        if model is not None:
            return StepResult(StepStatus.OK, f"{BUILTIN_VOICE_NAME}: {model}")
        return StepResult(
            StepStatus.ACTION,
            f"내장 음성의 모델을 아직 받지 않았습니다: {settings.resolved_builtin_model_dir}",
            hints=(
                "받아 두지 않으면 Windows에서는 Windows의 한국어 음성으로 대신 말하고, "
                "그 밖의 운영체제에서는 글로만 답합니다.",
            ),
        )

    async def apply(self) -> StepResult:
        """모델을 내려받아 받아 두는 폴더에 둡니다."""
        target = self._load_settings().resolved_builtin_model_dir
        self._say(f"  {BUILTIN_VOICE_NAME} 모델(130MB쯤)을 내려받습니다. 몇 분 걸릴 수 있습니다.")
        try:
            await self._store.download(target)
        except BuiltinVoiceModelError as error:
            return StepResult(
                StepStatus.ACTION,
                f"내장 음성의 모델을 내려받지 못했습니다: {error}",
                hints=(
                    "인터넷에 닿는지 확인하고 설치를 다시 돌리면 다시 받습니다.",
                    _SKIP_HINT,
                ),
            )
        return StepResult(StepStatus.DONE, f"내려받았습니다: {target}")
