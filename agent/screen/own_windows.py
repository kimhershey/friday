"""
@file own_windows.py
@description 화면(HST-SCR-01) — 프라이데이가 띄운 창을 알아보는 규칙입니다(PRE-09).
@module agent.screen.own_windows

화면을 찍을 때 프라이데이의 주 화면과 오버레이를 빼고, "지금 쓰는 창"을 고를 때도 건너뜁니다.
창의 제목이 프라이데이의 이름과 같거나, 그 이름 뒤에 프로그램의 이름이 붙은 꼴이면 프라이데이의 창으로 봅니다.
"""

from collections.abc import Collection, Sequence

# 브라우저가 제목 뒤에 자기 이름을 붙일 때 쓰는 이음표.
_TITLE_JOINERS = (" - ", " – ", " — ")


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


class OwnWindows:
    """프라이데이가 띄운 창인지 가려 주는 규칙."""

    def __init__(self, *, titles: Sequence[str], pids: Collection[int] = ()) -> None:
        """
        @param titles: 프라이데이의 창이 쓰는 제목(환경변수에서 읽은 값)
        @param pids: 프라이데이의 창을 띄우는 프로세스의 번호
        """
        self._titles = tuple(folded for folded in (_fold(title) for title in titles) if folded)
        self._pids = frozenset(pids)

    def is_own(self, pid: int, title: str) -> bool:
        """
        프라이데이가 띄운 창인지 봅니다.

        @param pid: 창을 가진 프로세스의 번호
        @param title: 창의 제목
        """
        if pid in self._pids:
            return True
        folded = _fold(title)
        for own_title in self._titles:
            if folded == own_title:
                return True
            if any(folded.startswith(own_title + joiner) for joiner in _TITLE_JOINERS):
                return True
        return False
