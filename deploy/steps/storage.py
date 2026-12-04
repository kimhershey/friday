"""
@file storage.py
@description 설치(DEP-INST-01) — Data Storage의 폴더를 만들고 쓸 수 있는지 확인하는 단계입니다.
@module deploy.steps.storage
"""

import os
from collections.abc import Callable
from pathlib import Path

from deploy.step import StepResult, StepStatus


class StorageStep:
    """
    모델, 학습 데이터, 백업이 놓이는 폴더를 맞추는 단계.

    @param load_root: `.env`의 FRIDAY_STORAGE_ROOT를 저장소 기준으로 푼 위치를 주는 함수
    """

    id = "storage"
    title = "Data Storage 폴더"
    optional = False

    def __init__(self, *, load_root: Callable[[], Path]) -> None:
        self._load_root = load_root

    async def check(self) -> StepResult:
        """폴더가 있고 쓸 수 있는지 봅니다."""
        root = self._load_root()
        if not root.is_dir():
            return StepResult(StepStatus.ACTION, f"폴더가 없습니다: {root}")
        if not os.access(root, os.W_OK):
            return StepResult(StepStatus.ACTION, f"폴더에 쓸 수 없습니다: {root}")
        return StepResult(StepStatus.OK, f"{root}")

    async def apply(self) -> StepResult:
        """폴더를 만듭니다."""
        root = self._load_root()
        root.mkdir(parents=True, exist_ok=True)
        confirmed = await self.check()
        if confirmed.status is not StepStatus.OK:
            return confirmed
        return StepResult(StepStatus.DONE, f"폴더를 만들었습니다: {root}")
