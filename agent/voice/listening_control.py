"""
@file listening_control.py
@description 음성 대화(HST-WAKE) — 백엔드의 명령으로 듣기를 끄고 켭니다(VO-08).
@module agent.voice.listening_control

트레이와 단축키의 음소거와 같은 일을, 말이나 글로 시켰을 때 백엔드가 명령으로 보냅니다.
"""

from agent.voice.voice_session import VoiceSession
from shared.domain.voice import ListeningState
from shared.protocol.host_audio import VoiceMuteArguments, VoiceMuteData


class ListeningControl:
    """
    듣기를 끄고 켜는 명령의 처리기.

    @param session: 음성 대화
    """

    def __init__(self, session: VoiceSession) -> None:
        self._session = session

    async def set_muted(self, arguments: VoiceMuteArguments) -> VoiceMuteData:
        """
        음소거를 켜거나 끕니다.

        @param arguments: 켤지 끌지
        @returns: 바꾼 뒤에 음소거인지
        """
        await self._session.set_muted(arguments.is_muted)
        is_muted = self._session.listening_state is ListeningState.MUTED
        return VoiceMuteData(is_muted=is_muted)
