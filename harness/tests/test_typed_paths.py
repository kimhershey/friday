"""
@file test_typed_paths.py
@description 사용자가 적은 Windows 경로를 모델이 바꿔 쓴 것을 도구 인자에서 되돌리는지 확인합니다.
@module harness.tests.test_typed_paths
"""

from harness.loop.typed_paths import restore_typed_paths
from harness.messages import ToolCall

_TYPED = r"C:\Agent\Friday\_check에 done.txt를 만들어 줘"


def _call(**arguments: object) -> ToolCall:
    return ToolCall(id="c1", name="write_file", arguments=arguments)


def test_backslash_dropped_before_an_underscore_is_restored() -> None:
    call = _call(path=r"C:\Agent\Friday_check\done.txt", content="hi")

    restored = restore_typed_paths(call, _TYPED)

    assert restored.arguments == {"path": r"C:\Agent\Friday\_check\done.txt", "content": "hi"}


def test_folder_itself_is_restored_and_nested_values_too() -> None:
    call = _call(paths=[r"C:\Agent\Friday_check"], options={"to": r"C:\Agent\Friday_check"})

    restored = restore_typed_paths(call, _TYPED)

    assert restored.arguments == {
        "paths": [r"C:\Agent\Friday\_check"],
        "options": {"to": r"C:\Agent\Friday\_check"},
    }


def test_path_written_as_typed_is_left_alone() -> None:
    call = _call(path=r"C:\Agent\Friday\_check\done.txt")

    assert restore_typed_paths(call, _TYPED) is call


def test_a_different_name_that_only_starts_alike_is_left_alone() -> None:
    call = _call(path=r"C:\Agent\Friday_checklist\done.txt")

    assert restore_typed_paths(call, _TYPED) is call


def test_paths_without_an_escaped_underscore_change_nothing() -> None:
    call = _call(path=r"C:\Agent\Friday_check\done.txt")

    assert restore_typed_paths(call, r"C:\Agent\Friday_check에 만들어 줘") is call
    assert restore_typed_paths(call, "메모장 열어 줘") is call
