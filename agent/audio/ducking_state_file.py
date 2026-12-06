"""
@file ducking_state_file.py
@description 소리(HST-AUD-04) — 낮춰 둔 다른 프로그램의 음량을 파일 하나에 적어 두는 어댑터입니다(VR-17).
@module agent.audio.ducking_state_file

에이전트가 음량을 낮춘 채로 꺼져도 다음에 띄울 때 되돌릴 수 있게 하려는 파일입니다.
이 PC 안에서만 쓰는 값이고, 지워도 됩니다(그러면 낮춘 채로 남은 음량을 되돌리지 못할 뿐입니다).
"""

import json
import logging
from collections.abc import Mapping
from pathlib import Path

from agent.audio.sound_ducking import DuckedVolume

logger = logging.getLogger(__name__)

_ENCODING = "utf-8"


class DuckingStateFile:
    """낮춰 둔 음량을 JSON 파일로 읽고 쓰는 `DuckingMemory`의 구현."""

    def __init__(self, path: Path) -> None:
        """
        @param path: 적어 둘 파일의 위치
        """
        self._path = path

    def load(self) -> dict[str, DuckedVolume]:
        """적어 둔 것을 읽습니다. 파일이 없거나 내용이 깨졌으면 빈 값입니다."""
        try:
            raw = json.loads(self._path.read_text(encoding=_ENCODING))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            logger.warning("낮춰 둔 음량의 기록을 읽지 못해 없는 것으로 봅니다.")
            return {}
        if not isinstance(raw, dict):
            return {}

        # 꼴이 맞는 항목만 받습니다.
        volumes: dict[str, DuckedVolume] = {}
        for key, item in raw.items():
            volume = _parse(item)
            if volume is not None:
                volumes[key] = volume
        return volumes

    def save(self, volumes: Mapping[str, DuckedVolume]) -> None:
        """
        적어 둔 것을 통째로 바꿉니다. 남은 것이 없으면 파일을 지웁니다.

        @raises OSError: 적지 못했을 때
        """
        if not volumes:
            self._path.unlink(missing_ok=True)
            return
        raw = {
            key: {"original": volume.original, "lowered": volume.lowered, "at": volume.at}
            for key, volume in volumes.items()
        }
        # 쓰다가 꺼져도 반쯤 쓴 파일이 남지 않게, 옆에 쓰고 바꿔치기합니다.
        self._path.parent.mkdir(parents=True, exist_ok=True)
        draft = self._path.with_name(self._path.name + ".tmp")
        draft.write_text(json.dumps(raw, ensure_ascii=False), encoding=_ENCODING)
        draft.replace(self._path)


def _parse(item: object) -> DuckedVolume | None:
    """파일의 항목 하나를 읽습니다. 꼴이 다르면 None."""
    if not isinstance(item, dict):
        return None
    values = [item.get("original"), item.get("lowered"), item.get("at")]
    numbers: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        numbers.append(float(value))
    original, lowered, at = numbers
    is_in_range = 0 <= original <= 1 and 0 <= lowered <= 1
    if not is_in_range:
        return None
    return DuckedVolume(original=original, lowered=lowered, at=at)
