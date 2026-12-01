"""
@file paths.py
@description 설정(CMN-CFG-01) — 저장소 루트와 상대 위치 해석을 한 곳에서 맡습니다.
@module shared.config.paths
"""

from pathlib import Path

# 저장소 루트. shared/config/paths.py에서 두 단계 위입니다.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]


def resolve_project_path(path: Path) -> Path:
    """
    환경변수로 받은 위치를 절대 위치로 바꿉니다.

    상대 위치는 실행한 디렉터리가 아니라 저장소 루트를 기준으로 풀어,
    어느 실행 단위가 읽어도 같은 곳을 가리키게 합니다.

    @param path: 환경변수에서 읽은 위치(상대 또는 절대)
    @returns: 절대 위치
    """
    if path.is_absolute():
        return path
    return (PROJECT_ROOT / path).resolve()
