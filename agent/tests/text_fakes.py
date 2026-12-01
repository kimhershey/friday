"""
@file text_fakes.py
@description 받아 적기와 클립보드 테스트가 함께 쓰는 가짜 운영체제입니다(PC-09).
@module agent.tests.text_fakes

실제 키보드 입력이나 클립보드는 건드리지 않습니다. 호스트 에이전트의 테스트와 통합 테스트가 함께 씁니다.
"""


class FakeTextDevice:
    """적은 글과 클립보드의 내용을 적어 두는 가짜 운영체제."""

    def __init__(self) -> None:
        self.typed: list[str] = []
        # None이면 클립보드가 비었거나 글이 아닌 것이 들어 있습니다.
        self.clipboard: str | None = None
        self.failure: OSError | None = None

    def type_text(self, text: str) -> None:
        if self.failure is not None:
            raise self.failure
        self.typed.append(text)

    def clipboard_text(self) -> str | None:
        if self.failure is not None:
            raise self.failure
        return self.clipboard

    def set_clipboard_text(self, text: str) -> None:
        if self.failure is not None:
            raise self.failure
        self.clipboard = text
