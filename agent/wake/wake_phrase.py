"""
@file wake_phrase.py
@description 호출과 듣기(HST-WAKE-01) — 받아 적은 글의 첫머리가 호출어("프라이데이")인지 가리는 계산입니다.
@module agent.wake.wake_phrase

음성 인식은 같은 낱말을 조금씩 다르게 받아 적습니다("프라이 데이", "후라이데이", "Friday").
띄어쓰기와 문장 부호를 지우고, 받아들이는 꼴 가운데 하나로 시작하는지 봅니다.
호출어는 말의 맨 앞에 있을 때만 호출로 봅니다. 대화 중에 나온 "프라이데이"로는 깨어나지 않습니다.
"""

import unicodedata
from collections.abc import Sequence

# 인식기가 "프라이데이"를 받아 적는 흔한 꼴. 설정으로 더하거나 바꿀 수 있습니다.
DEFAULT_WAKE_FORMS = ("프라이데이", "프라이대이", "후라이데이", "friday")


def normalize_spoken_text(text: str) -> str:
    """
    받아 적은 글에서 글자와 숫자만 남기고 소문자로 바꿉니다.

    @param text: 인식기가 받아 적은 글
    @returns: 띄어쓰기와 문장 부호를 지운 글
    """
    composed = unicodedata.normalize("NFC", text).lower()
    return "".join(character for character in composed if character.isalnum())


class WakePhrase:
    """
    호출어의 받아들이는 꼴들.

    @param forms: 호출어로 받아들이는 글. 띄어쓰기와 대소문자는 가리지 않습니다.
    """

    def __init__(self, forms: Sequence[str] = DEFAULT_WAKE_FORMS) -> None:
        normalized = {normalize_spoken_text(form) for form in forms}
        # 긴 꼴부터 견줘, 짧은 꼴이 긴 꼴의 앞부분일 때도 남는 말을 바르게 자릅니다.
        self._forms = sorted((form for form in normalized if form), key=len, reverse=True)
        if not self._forms:
            raise ValueError("호출어가 비어 있습니다")

    def opens(self, transcript: str) -> bool:
        """
        받아 적은 글이 호출어로 시작하는지 봅니다.

        @param transcript: 인식기가 받아 적은 글
        @returns: 첫머리가 호출어면 True
        """
        return self.rest_after(transcript) is not None

    def rest_after(self, transcript: str) -> str | None:
        """
        받아 적은 글이 호출어로 시작하면, 호출어 뒤에 남는 말을 돌려줍니다.

        @param transcript: 인식기가 받아 적은 글
        @returns: 호출어 뒤의 글(띄어쓰기와 문장 부호를 지운 것). 호출만 했으면 빈 글,
            호출어로 시작하지 않으면 None
        """
        spoken = normalize_spoken_text(transcript)
        for form in self._forms:
            if spoken.startswith(form):
                return spoken[len(form) :]
        return None
