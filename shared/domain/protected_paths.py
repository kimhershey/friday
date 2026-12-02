"""
@file protected_paths.py
@description 도메인 규칙 — 프라이데이가 바꾸지 않는 폴더(시스템 폴더)를 가려냅니다. 파일을 바꾸는 동작의 금지 등급에 씁니다(PC-02).
@module shared.domain.protected_paths

경로의 글만 보고 판단합니다. 파일 시스템에는 닿지 않습니다. 백엔드는 등급을 정할 때 모델이 준 경로로,
호스트 에이전트는 수행하기 직전에 실제 위치로 푼 경로로 한 번 더 확인합니다.
"""

import ntpath
import posixpath

# Windows에서 통째로 지키는 폴더(드라이브 바로 아래의 이름, 소문자). 그 안의 것도 모두 바꾸지 않습니다.
_WINDOWS_TREES = frozenset(
    {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "$recycle.bin",
        "system volume information",
        "recovery",
        "boot",
        "efi",
    }
)
# Windows에서 그 자체와 바로 아래 폴더(사용자 프로필 전체)만 지키는 폴더. 프로필 안의 문서는 바꿀 수 있습니다.
_WINDOWS_SHELLS = frozenset({"users", "documents and settings"})

# 그 밖의 운영체제에서 통째로 지키는 폴더.
_POSIX_TREES = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib32",
    "/lib64",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
    "/System",
    "/Library",
    "/Applications",
    "/private",
)
# 그 자체만 지키는 폴더. 그 안의 것은 바꿀 수 있습니다.
_POSIX_SELF_ONLY = frozenset({"/", "/tmp", "/opt", "/mnt", "/media", "/srv", "/Volumes"})  # noqa: S108
# 그 자체와 바로 아래 폴더(사용자 폴더 전체)만 지키는 폴더.
_POSIX_SHELLS = ("/home", "/Users")

_HOME_MARK = "~"
_WINDOWS_DRIVE_LENGTH = 2


def _looks_like_windows(path: str) -> bool:
    """드라이브 글자나 역슬래시가 있으면 Windows의 경로로 봅니다."""
    has_drive = len(path) >= _WINDOWS_DRIVE_LENGTH and path[0].isalpha() and path[1] == ":"
    return has_drive or "\\" in path


def _is_windows_protected(path: str) -> bool:
    """Windows의 경로가 시스템 폴더이거나 그 안인지 봅니다."""
    drive, tail = ntpath.splitdrive(ntpath.normpath(path))
    # 네트워크 공유(\\\\서버\\공유)는 이 PC의 시스템 폴더가 아닙니다.
    if drive.startswith("\\\\"):
        return False
    parts = [part.casefold() for part in tail.split("\\") if part]
    # 드라이브 그 자체.
    if not parts:
        return True
    if parts[0] in _WINDOWS_TREES:
        return True
    is_profile_or_above = len(parts) <= _WINDOWS_DRIVE_LENGTH
    return parts[0] in _WINDOWS_SHELLS and is_profile_or_above


def _is_posix_protected(path: str) -> bool:
    """Windows가 아닌 운영체제의 경로가 시스템 폴더이거나 그 안인지 봅니다."""
    normal = posixpath.normpath(path)
    # normpath는 맨 앞의 슬래시 두 개를 남깁니다.
    if normal.startswith("//"):
        normal = normal[1:]
    if normal in _POSIX_SELF_ONLY:
        return True
    for tree in _POSIX_TREES:
        if normal == tree or normal.startswith(f"{tree}/"):
            return True
    for shell in _POSIX_SHELLS:
        if normal == shell:
            return True
        # 바로 아래 폴더는 사용자 한 명의 폴더 전체입니다.
        inside = normal.removeprefix(f"{shell}/")
        if inside != normal and "/" not in inside:
            return True
    return False


def _is_home_protected(rest: str) -> bool:
    """`~` 뒤의 글이 사용자 폴더 그 자체이거나 그 밖을 가리키는지 봅니다."""
    # "~다른사용자"는 누구의 폴더인지 알 수 없으므로 지킵니다.
    if rest and rest[0] not in "/\\":
        return True
    inside = posixpath.normpath(rest.replace("\\", "/").lstrip("/") or ".")
    is_home_itself = inside == "."
    escapes_home = inside == ".." or inside.startswith("../")
    return is_home_itself or escapes_home


def is_protected_path(path: str) -> bool:
    """
    경로가 프라이데이가 바꾸지 않는 폴더(시스템 폴더, 드라이브나 사용자 폴더 그 자체)인지 봅니다.

    `~`로 시작하는 경로는 사용자 폴더 안으로 봅니다. `~` 그 자체는 사용자 폴더 전체라 지킵니다.
    절대 경로가 아니면 여기서는 판단하지 않습니다(호스트 에이전트가 실제 위치로 풀어 다시 확인합니다).

    @param path: 확인할 경로
    @returns: 바꾸면 안 되는 곳이면 True
    """
    text = path.strip()
    if not text:
        return False
    if text.startswith(_HOME_MARK):
        return _is_home_protected(text[len(_HOME_MARK) :])
    if _looks_like_windows(text):
        return _is_windows_protected(text)
    if text.startswith("/"):
        return _is_posix_protected(text)
    return False
