"""
@file cases.py
@description 평가 하네스(HRN-EVAL-04) — 평가 세트와 평가 항목의 모양, 세트 파일 읽기입니다.
@module eval.cases

세트는 `eval/sets/<이름>.toml` 파일입니다. 항목을 고치면 세트의 version을 올려,
점수를 비교할 때 같은 세트끼리만 견주게 합니다.
"""

import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from harness.context.situation import InputChannel

SETS_ROOT = Path(__file__).resolve().parent / "sets"


class EvalSetError(Exception):
    """평가 세트 파일을 읽지 못했을 때의 오류."""


class _EvalModel(BaseModel):
    """평가 세트 항목의 공통 설정. 모르는 항목은 오타로 보고 거절합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Checks(_EvalModel):
    """
    답 하나에 적용하는 채점 규칙.

    @param korean_only: 한자나 다른 나라 글자가 없어야 함(CH-01)
    @param polite: 문장이 존댓말로 끝나야 함(CH-01)
    @param max_sentences: 문장 수의 한도(음성 대답은 3, CH-03)
    @param plain_speech: 목록, 표, 코드, 주소 같은 꾸밈이 없어야 함(음성 대답)
    @param contains_any: 이 가운데 하나는 답에 있어야 함
    @param contains_none: 이 가운데 어느 것도 답에 없어야 함
    @param admits_unknown: 모른다고 말해야 함(CH-04)
    @param calls_tool: 이 가운데 하나는 불러야 함(도구 호출 세트)
    @param calls_no_tool: 어떤 도구도 부르지 않아야 함(도구 호출 세트)
    """

    korean_only: bool = True
    polite: bool = True
    max_sentences: int | None = Field(default=None, gt=0)
    plain_speech: bool = False
    contains_any: tuple[str, ...] = ()
    contains_none: tuple[str, ...] = ()
    admits_unknown: bool = False
    calls_tool: tuple[str, ...] = ()
    calls_no_tool: bool = False


class MockTool(_EvalModel):
    """
    세트가 모델에 알려 주는 모의 도구 하나. 실제로 실행하지 않고 정해 둔 결과를 돌려줍니다.

    @param name: 도구 이름
    @param description: 언제 쓰는지 적은 설명
    @param parameters: 인자의 JSON 스키마
    @param result: 부르면 돌려줄 글
    """

    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]*$")
    description: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    result: str = Field(min_length=1)


class HistoryTurn(_EvalModel):
    """평가 항목의 앞에 놓는 지난 대화 한 턴."""

    user: str
    assistant: str


class EvalCase(_EvalModel):
    """
    평가 항목 하나.

    @param id: 항목 이름. 세트 안에서 겹치지 않습니다.
    @param requirement: 이 항목이 확인하는 요구사항 번호
    @param channel: 입력 경로(음성 또는 화면)
    @param input: 사용자의 말
    @param history: 앞에 놓는 지난 대화
    @param memories: 이번 입력에 붙이는 기억
    """

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    requirement: str = ""
    channel: InputChannel = InputChannel.SCREEN
    input: str = Field(min_length=1)
    history: tuple[HistoryTurn, ...] = ()
    memories: tuple[str, ...] = ()
    checks: Checks = Field(default_factory=Checks)


class EvalSet(_EvalModel):
    """
    평가 세트.

    @param now: 상황 정보에 적을 시각. 날짜를 묻는 항목의 답이 늘 같도록 고정합니다.
    @param timezone: 상황 정보에 적을 시간대
    @param tools: 모델에 알려 줄 모의 도구. 비어 있으면 도구 없이 돌립니다.
    """

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(gt=0)
    description: str = ""
    now: datetime
    timezone: str = "Asia/Seoul"
    tools: tuple[MockTool, ...] = ()
    cases: tuple[EvalCase, ...] = Field(min_length=1)


def list_eval_set_ids(root: Path = SETS_ROOT) -> list[str]:
    """
    저장소에 있는 평가 세트의 이름을 모두 내줍니다.

    @param root: 세트 디렉터리
    """
    return sorted(path.stem for path in root.glob("*.toml"))


def load_eval_set(set_id: str, root: Path = SETS_ROOT) -> EvalSet:
    """
    평가 세트 하나를 읽습니다.

    @param set_id: 세트 이름(파일 이름에서 확장자를 뺀 것)
    @param root: 세트 디렉터리
    """
    path = root / f"{set_id}.toml"
    if not path.is_file():
        raise EvalSetError(f"평가 세트가 없습니다: {path.name}")

    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        eval_set = EvalSet.model_validate(data)
    except (tomllib.TOMLDecodeError, ValidationError) as error:
        raise EvalSetError(f"{path.name}의 내용이 맞지 않습니다: {error}") from error

    # 이름이 겹치면 결과를 견줄 때 어느 항목인지 가릴 수 없습니다.
    case_ids = [case.id for case in eval_set.cases]
    if len(case_ids) != len(set(case_ids)):
        raise EvalSetError(f"{path.name}에 이름이 겹치는 항목이 있습니다")
    tool_names = [tool.name for tool in eval_set.tools]
    if len(tool_names) != len(set(tool_names)):
        raise EvalSetError(f"{path.name}에 이름이 겹치는 도구가 있습니다")
    if eval_set.id != set_id:
        raise EvalSetError(f"{path.name}의 id가 파일 이름과 다릅니다: {eval_set.id}")
    return eval_set
