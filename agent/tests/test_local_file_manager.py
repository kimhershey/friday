"""
@file test_local_file_manager.py
@description 파일 처리(HST-CTL-03)가 실제 파일 시스템에서 찾고, 만들고, 옮기고, 복사하고, 지우는지와 지키는 규칙을 확인합니다(PC-02).
@module agent.tests.test_local_file_manager

시험용 폴더 안에서만 실제 파일을 다룹니다. 여는 프로그램과 휴지통은 가짜로 바꿔 둡니다.
"""

import asyncio
import threading
import unicodedata
from pathlib import Path

import pytest

from agent.control import local_file_manager
from agent.control.local_file_manager import LocalFileManager
from agent.control.ports import ControlError
from shared.protocol.host_control import (
    ControlErrorCode,
    FileCreateArguments,
    FileDeleteArguments,
    FileKind,
    FileSearchArguments,
    FileTransferArguments,
)


class _Desk:
    """시험용 사용자 폴더와, 열기와 휴지통의 기록."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.opened: list[Path] = []
        self.trashed: list[Path] = []
        self.files = LocalFileManager(
            home=home, opener=self.opened.append, trash=self.trashed.append
        )

    def write(self, relative: str, text: str = "내용") -> Path:
        """사용자 폴더 아래에 파일을 만듭니다."""
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


@pytest.fixture
def desk(tmp_path: Path) -> _Desk:
    home = tmp_path / "home"
    home.mkdir()
    return _Desk(home.resolve())


def _transfer(source: Path | str, destination: Path | str) -> FileTransferArguments:
    return FileTransferArguments(source=str(source), destination=str(destination))


async def _refused(work: object) -> ControlError:
    """작업이 거부되는지 보고 그 오류를 돌려줍니다."""
    assert asyncio.iscoroutine(work)
    with pytest.raises(ControlError) as caught:
        await work
    return caught.value


# ── 찾기 ─────────────────────────────────────────────────────


async def test_search_finds_names_holding_every_word(desk: _Desk) -> None:
    desk.write("Documents/2026 여행 보고서.docx")
    desk.write("Documents/여행 사진.png")
    desk.write("Documents/회의 보고서.docx")

    found = await desk.files.search(FileSearchArguments(query="보고서 여행"))

    assert [Path(item.path).name for item in found.items] == ["2026 여행 보고서.docx"]
    assert found.root == str(desk.home)
    assert found.is_truncated is False
    assert found.items[0].is_folder is False
    assert found.items[0].size_bytes > 0


async def test_search_ignores_case_and_matches_wildcards(desk: _Desk) -> None:
    desk.write("Notes/Plan.TXT")
    desk.write("Notes/plan.md")

    by_word = await desk.files.search(FileSearchArguments(query="PLAN"))
    by_shape = await desk.files.search(FileSearchArguments(query="*.txt"))

    assert len(by_word.items) == 2
    assert [Path(item.path).name for item in by_shape.items] == ["Plan.TXT"]


async def test_search_matches_korean_names_stored_as_separate_letters(desk: _Desk) -> None:
    desk.write(unicodedata.normalize("NFD", "가계부.xlsx"))

    found = await desk.files.search(FileSearchArguments(query="가계부"))

    assert len(found.items) == 1


async def test_search_lists_shallow_folders_first_and_stops_at_the_limit(desk: _Desk) -> None:
    desk.write("a/b/c/memo.txt")
    desk.write("a/memo.txt")
    desk.write("memo.txt")

    found = await desk.files.search(FileSearchArguments(query="memo", limit=2))

    assert [item.path for item in found.items] == [
        str(desk.home / "memo.txt"),
        str(desk.home / "a" / "memo.txt"),
    ]
    assert found.is_truncated is True


async def test_search_can_ask_for_folders_only(desk: _Desk) -> None:
    desk.write("사진/사진 목록.txt")

    found = await desk.files.search(FileSearchArguments(query="사진", kind=FileKind.FOLDER))

    assert [item.path for item in found.items] == [str(desk.home / "사진")]
    assert found.items[0].is_folder is True


async def test_search_skips_hidden_and_program_data_folders(desk: _Desk) -> None:
    desk.write(".cache/secret-note.txt")
    desk.write("AppData/Roaming/secret-note.txt")
    desk.write("Documents/secret-note.txt")

    found = await desk.files.search(FileSearchArguments(query="secret-note"))

    assert [item.path for item in found.items] == [str(desk.home / "Documents" / "secret-note.txt")]


async def test_search_looks_inside_a_skipped_folder_when_it_is_the_root(desk: _Desk) -> None:
    desk.write("AppData/Roaming/settings.json")

    found = await desk.files.search(FileSearchArguments(query="settings", root="~/AppData"))

    assert len(found.items) == 1


async def test_search_fails_when_the_root_is_missing(desk: _Desk) -> None:
    error = await _refused(desk.files.search(FileSearchArguments(query="a", root="~/없는 폴더")))

    assert error.code is ControlErrorCode.FAILED


async def test_search_reports_truncation_when_time_runs_out(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "a").mkdir(parents=True)
    files = LocalFileManager(home=home, search_seconds=-1.0)

    found = await files.search(FileSearchArguments(query="a"))

    assert found.items == []
    assert found.is_truncated is True


# ── 알아보기와 열기 ───────────────────────────────────────────


async def test_inspect_tells_what_is_there(desk: _Desk) -> None:
    desk.write("Reports/a.txt", "12345")
    desk.write("Reports/old/b.txt")

    missing = await desk.files.inspect("~/없음.txt")
    file = await desk.files.inspect("~/Reports/a.txt")
    folder = await desk.files.inspect(str(desk.home / "Reports"))

    assert missing.exists is False
    assert (file.exists, file.is_folder, file.file_count, file.size_bytes) == (True, False, 1, 5)
    assert (folder.is_folder, folder.file_count, folder.is_count_capped) == (True, 2, False)
    assert folder.path == str(desk.home / "Reports")


async def test_open_hands_the_path_to_the_default_program(desk: _Desk) -> None:
    report = desk.write("보고서.docx")

    result = await desk.files.open("~/보고서.docx")

    assert desk.opened == [report]
    assert result.path == str(report)


async def test_open_fails_for_a_missing_path(desk: _Desk) -> None:
    error = await _refused(desk.files.open("~/없음.txt"))

    assert error.code is ControlErrorCode.FAILED
    assert desk.opened == []


async def test_relative_paths_are_rejected(desk: _Desk) -> None:
    error = await _refused(desk.files.open("Documents/a.txt"))

    assert error.code is ControlErrorCode.INVALID_ARGUMENTS


# ── 만들기 ───────────────────────────────────────────────────


async def test_create_makes_a_folder_and_a_text_file(desk: _Desk) -> None:
    folder = await desk.files.create(FileCreateArguments(path="~/여행/사진", is_folder=True))
    note = await desk.files.create(FileCreateArguments(path="~/여행/메모.txt", text="준비물\n여권"))

    assert (desk.home / "여행" / "사진").is_dir()
    assert (desk.home / "여행" / "메모.txt").read_text(encoding="utf-8") == "준비물\n여권"
    assert folder.path == str(desk.home / "여행" / "사진")
    assert note.file_count == 1


async def test_create_never_overwrites(desk: _Desk) -> None:
    desk.write("메모.txt", "원래 글")

    error = await _refused(desk.files.create(FileCreateArguments(path="~/메모.txt", text="새 글")))

    assert error.code is ControlErrorCode.FAILED
    assert (desk.home / "메모.txt").read_text(encoding="utf-8") == "원래 글"


@pytest.mark.parametrize("path", ["/etc/friday-test.txt", "~", "/usr/local/friday-test"])
async def test_create_refuses_protected_places(desk: _Desk, path: str) -> None:
    error = await _refused(desk.files.create(FileCreateArguments(path=path, is_folder=True)))

    assert error.code is ControlErrorCode.FAILED
    assert "바꾸지 않습니다" in error.detail


# ── 옮기기 ───────────────────────────────────────────────────


async def test_move_renames_a_file(desk: _Desk) -> None:
    desk.write("초안.txt", "글")

    result = await desk.files.move(_transfer("~/초안.txt", "~/최종.txt"))

    assert not (desk.home / "초안.txt").exists()
    assert (desk.home / "최종.txt").read_text(encoding="utf-8") == "글"
    assert (result.path, result.file_count) == (str(desk.home / "최종.txt"), 1)


async def test_move_into_an_existing_folder_keeps_the_name(desk: _Desk) -> None:
    desk.write("Downloads/사진/a.png")
    desk.write("Downloads/사진/b.png")
    (desk.home / "Pictures").mkdir()

    result = await desk.files.move(_transfer("~/Downloads/사진", "~/Pictures"))

    assert (desk.home / "Pictures" / "사진" / "a.png").is_file()
    assert not (desk.home / "Downloads" / "사진").exists()
    assert (result.path, result.file_count) == (str(desk.home / "Pictures" / "사진"), 2)


async def test_move_refuses_to_overwrite(desk: _Desk) -> None:
    desk.write("a.txt", "가")
    desk.write("b.txt", "나")
    desk.write("box/a.txt", "다")

    by_name = await _refused(desk.files.move(_transfer("~/a.txt", "~/b.txt")))
    into_folder = await _refused(desk.files.move(_transfer("~/a.txt", "~/box")))

    assert "이미 있어" in by_name.detail
    assert "이미 있어" in into_folder.detail
    assert (desk.home / "a.txt").read_text(encoding="utf-8") == "가"
    assert (desk.home / "b.txt").read_text(encoding="utf-8") == "나"
    assert (desk.home / "box" / "a.txt").read_text(encoding="utf-8") == "다"


async def test_move_needs_the_destination_folder_to_exist(desk: _Desk) -> None:
    desk.write("a.txt")

    as_folder = await _refused(desk.files.move(_transfer("~/a.txt", "~/없는 폴더/")))
    under_missing = await _refused(desk.files.move(_transfer("~/a.txt", "~/없는 폴더/a.txt")))

    assert "폴더가 없습니다" in as_folder.detail
    assert "폴더가 없습니다" in under_missing.detail
    assert (desk.home / "a.txt").is_file()


async def test_file_sent_to_a_missing_name_without_extension_is_not_renamed(desk: _Desk) -> None:
    desk.write("_check/report.txt", "글")

    moved = await _refused(desk.files.move(_transfer("~/_check/report.txt", "~/_check/archive")))
    copied = await _refused(desk.files.copy(_transfer("~/_check/report.txt", "~/_check/archive")))

    # 확장자 없는 "archive" 파일을 만들지 않고, 폴더를 먼저 만들라고 알립니다.
    assert "폴더를 만드세요" in moved.detail
    assert "폴더를 만드세요" in copied.detail
    assert (desk.home / "_check" / "report.txt").read_text(encoding="utf-8") == "글"
    assert not (desk.home / "_check" / "archive").exists()


async def test_names_without_extension_can_still_be_renamed(desk: _Desk) -> None:
    desk.write("README", "글")
    desk.write("box/a.txt", "가")

    await desk.files.move(_transfer("~/README", "~/NOTES"))
    await desk.files.move(_transfer("~/box", "~/상자"))

    assert (desk.home / "NOTES").read_text(encoding="utf-8") == "글"
    assert (desk.home / "상자" / "a.txt").is_file()


async def test_move_refuses_same_place_and_into_itself(desk: _Desk) -> None:
    desk.write("box/a.txt")

    same = await _refused(desk.files.move(_transfer("~/box", "~/box")))
    inside = await _refused(desk.files.move(_transfer("~/box", "~/box/inner")))

    assert "같습니다" in same.detail
    assert "자기 안" in inside.detail
    assert (desk.home / "box" / "a.txt").is_file()


async def test_move_treats_a_second_name_of_the_same_file_as_taken(desk: _Desk) -> None:
    original = desk.write("a.txt", "가")
    (desk.home / "b.txt").hardlink_to(original)

    error = await _refused(desk.files.move(_transfer("~/a.txt", "~/b.txt")))

    assert "이미 있어" in error.detail
    assert original.is_file()


async def test_move_refuses_a_shortcut_that_leads_into_a_system_folder(desk: _Desk) -> None:
    desk.write("a.txt")
    (desk.home / "shortcut").symlink_to("/etc", target_is_directory=True)

    into = await _refused(desk.files.move(_transfer("~/a.txt", "~/shortcut")))
    under = await _refused(desk.files.move(_transfer("~/a.txt", "~/shortcut/a.txt")))

    assert "바꾸지 않습니다" in into.detail
    assert "바꾸지 않습니다" in under.detail
    assert (desk.home / "a.txt").is_file()


async def test_move_refuses_to_take_things_out_of_system_folders(desk: _Desk) -> None:
    error = await _refused(desk.files.move(_transfer("/etc/hosts", "~/hosts")))

    assert "바꾸지 않습니다" in error.detail
    assert not (desk.home / "hosts").exists()


# ── 복사 ─────────────────────────────────────────────────────


async def test_copy_duplicates_a_file_and_a_folder(desk: _Desk) -> None:
    desk.write("Reports/a.txt", "가")
    desk.write("Reports/old/b.txt", "나")

    file = await desk.files.copy(_transfer("~/Reports/a.txt", "~/a 사본.txt"))
    folder = await desk.files.copy(_transfer("~/Reports", "~/Reports 사본"))

    assert (desk.home / "a 사본.txt").read_text(encoding="utf-8") == "가"
    assert (desk.home / "Reports 사본" / "old" / "b.txt").read_text(encoding="utf-8") == "나"
    assert (desk.home / "Reports" / "a.txt").is_file()
    assert (file.file_count, folder.file_count) == (1, 2)


async def test_copy_may_read_from_a_system_folder_but_not_write_into_one(desk: _Desk) -> None:
    desk.write("a.txt")

    out = await desk.files.copy(_transfer("/etc/hosts", "~/hosts.txt"))
    error = await _refused(desk.files.copy(_transfer("~/a.txt", "/etc/friday-test.txt")))

    assert out.path == str(desk.home / "hosts.txt")
    assert (desk.home / "hosts.txt").is_file()
    assert "바꾸지 않습니다" in error.detail


async def test_copy_refuses_to_overwrite_or_copy_onto_itself(desk: _Desk) -> None:
    desk.write("a.txt", "가")
    desk.write("b.txt", "나")

    existing = await _refused(desk.files.copy(_transfer("~/a.txt", "~/b.txt")))
    itself = await _refused(desk.files.copy(_transfer("~/a.txt", "~/a.txt")))

    assert "이미 있어" in existing.detail
    assert "같습니다" in itself.detail
    assert (desk.home / "b.txt").read_text(encoding="utf-8") == "나"


async def test_copy_that_is_told_to_stop_leaves_nothing_half_done(desk: _Desk) -> None:
    desk.write("big/a.bin", "x" * 10)
    stop = threading.Event()
    stop.set()

    with pytest.raises(local_file_manager._StoppedError):
        desk.files._copy(_transfer("~/big", "~/big 사본"), stop)

    assert not (desk.home / "big 사본").exists()
    assert (desk.home / "big" / "a.bin").is_file()


# ── 지우기 ───────────────────────────────────────────────────


async def test_delete_sends_to_the_trash_by_default(desk: _Desk) -> None:
    desk.write("old/a.txt")
    desk.write("old/b.txt")

    result = await desk.files.delete(FileDeleteArguments(path="~/old"))

    assert desk.trashed == [desk.home / "old"]
    assert (result.path, result.file_count) == (str(desk.home / "old"), 2)


async def test_delete_permanently_removes_files_and_folders(desk: _Desk) -> None:
    desk.write("old/a.txt")
    desk.write("b.txt")

    await desk.files.delete(FileDeleteArguments(path="~/old", permanent=True))
    await desk.files.delete(FileDeleteArguments(path="~/b.txt", permanent=True))

    assert not (desk.home / "old").exists()
    assert not (desk.home / "b.txt").exists()
    assert desk.trashed == []


async def test_delete_removes_a_shortcut_without_touching_what_it_points_to(desk: _Desk) -> None:
    desk.write("real/a.txt")
    (desk.home / "shortcut").symlink_to(desk.home / "real", target_is_directory=True)

    result = await desk.files.delete(FileDeleteArguments(path="~/shortcut", permanent=True))

    assert not (desk.home / "shortcut").exists(follow_symlinks=False)
    assert (desk.home / "real" / "a.txt").is_file()
    assert result.file_count == 1


@pytest.mark.parametrize("path", ["/etc/hosts", "/usr", "~", "/"])
async def test_delete_refuses_protected_places(desk: _Desk, path: str) -> None:
    error = await _refused(desk.files.delete(FileDeleteArguments(path=path, permanent=True)))

    assert error.code is ControlErrorCode.FAILED
    assert "바꾸지 않습니다" in error.detail
    assert desk.home.is_dir()


async def test_delete_refuses_a_folder_that_holds_the_user_folder(tmp_path: Path) -> None:
    home = tmp_path / "profiles" / "me"
    home.mkdir(parents=True)
    files = LocalFileManager(home=home, trash=lambda _path: None)

    error = await _refused(
        files.delete(FileDeleteArguments(path=str(tmp_path / "profiles"), permanent=True))
    )

    assert "바꾸지 않습니다" in error.detail
    assert home.is_dir()


async def test_delete_fails_for_a_missing_path(desk: _Desk) -> None:
    error = await _refused(desk.files.delete(FileDeleteArguments(path="~/없음.txt")))

    assert error.code is ControlErrorCode.FAILED
    assert desk.trashed == []
