"""
@file test_protected_paths.py
@description 프라이데이가 바꾸지 않는 폴더(시스템 폴더)를 가려내는 규칙을 확인합니다(PC-02).
@module shared.tests.test_protected_paths
"""

import pytest

from shared.domain.protected_paths import is_protected_path


@pytest.mark.parametrize(
    "path",
    [
        "C:\\",
        "c:",
        "D:\\",
        "C:\\Windows",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
        "c:\\windows\\system32",
        "C:/Windows/System32",
        "C:\\Program Files\\App\\app.exe",
        "C:\\Program Files (x86)\\App",
        "C:\\ProgramData\\Microsoft",
        "C:\\$Recycle.Bin",
        "C:\\Users",
        "C:\\Users\\taehun",
        "C:\\Users\\taehun\\",
        # 위로 올라가는 경로로 돌아 들어가도 같습니다.
        "C:\\Users\\taehun\\Documents\\..\\..\\..\\Windows\\System32",
        "C:\\Users\\taehun\\Documents\\..",
    ],
)
def test_windows_system_folders_are_protected(path: str) -> None:
    assert is_protected_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "C:\\Users\\taehun\\Documents",
        "C:\\Users\\taehun\\Documents\\report.docx",
        "C:\\Users\\taehun\\Desktop\\Windows",
        "D:\\Games\\save.dat",
        "D:\\Windows Backup\\a.zip",
        "\\\\nas\\share\\Windows\\a.txt",
    ],
)
def test_windows_user_files_are_not_protected(path: str) -> None:
    assert not is_protected_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "//",
        "/etc/passwd",
        "/usr/local/bin",
        "/var/lib/postgresql",
        "/home",
        "/home/taehun",
        "/home/taehun/",
        "/Users/taehun",
        "/tmp",  # noqa: S108
        "/home/taehun/docs/../../../etc/passwd",
        "/home/taehun/..",
        "/System/Library",
    ],
)
def test_posix_system_folders_are_protected(path: str) -> None:
    assert is_protected_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "/home/taehun/docs",
        "/home/taehun/docs/a.txt",
        "/tmp/work/a.txt",  # noqa: S108
        "/mnt/data/a.txt",
        "/etcetera",
    ],
)
def test_posix_user_files_are_not_protected(path: str) -> None:
    assert not is_protected_path(path)


@pytest.mark.parametrize(
    "path", ["~", "~/", "~\\", "~/.", "~/..", "~/Documents/../..", "~root", "~other/a"]
)
def test_home_itself_and_anything_outside_it_is_protected(path: str) -> None:
    assert is_protected_path(path)


@pytest.mark.parametrize(
    "path", ["~/Documents", "~/Documents/a.txt", "~\\Desktop\\메모.txt", "~/a/../b"]
)
def test_files_inside_home_are_not_protected(path: str) -> None:
    assert not is_protected_path(path)


@pytest.mark.parametrize("path", ["", "   ", "notes.txt", "docs/a.txt"])
def test_paths_that_are_not_absolute_are_left_to_the_host_agent(path: str) -> None:
    assert not is_protected_path(path)
