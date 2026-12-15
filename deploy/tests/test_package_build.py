"""
@file test_package_build.py
@description 설치 파일 만들기(deploy.package)의 고르기와 읽기 로직을 확인합니다. 바깥 프로그램과 네트워크는 쓰지 않습니다.
@module deploy.tests.test_package_build
"""

import hashlib
import zipfile
from pathlib import Path, PurePosixPath

import pytest

from deploy.package.__main__ import PART_NAMES, choose_parts, read_project_version
from deploy.package.bundled import choose_llama_file, choose_postgres_file
from deploy.package.components import DOWNLOADED_COMPONENTS, WAKE_MODEL, Component
from deploy.package.download import PackageBuildError, extract, fetch, sha256_of
from deploy.package.installer import installer_name
from deploy.package.launcher import file_version
from deploy.package.notices import (
    PackageNotice,
    read_npm_license,
    read_python_license,
    render_notices,
)
from deploy.package.stage import find_local_settings, is_app_file
from deploy.package.vcruntime import choose_runtime_folder, copy_missing_libraries
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import AgentWakeSettings

# ── 코드 고르기 ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    [
        "scheduler/__main__.py",
        "backend/app/main.py",
        "shared/db/migrations/versions/0001_first.py",
        "deploy/catalog.py",
        "profiles/gemma.toml",
        ".env.example",
        "LICENSE",
    ],
)
def test_runtime_code_is_packaged(path: str) -> None:
    assert is_app_file(PurePosixPath(path))


@pytest.mark.parametrize(
    "path",
    [
        "scheduler/tests/test_startup.py",
        "backend/app/tests/fakes.py",
        "deploy/package/stage.py",
        "deploy/windows/install.ps1",
        "docs/install.md",
        "web/src/app/page.tsx",
        "pyproject.toml",
        ".github/workflows/ci.yml",
    ],
)
def test_tests_build_tools_and_other_folders_are_left_out(path: str) -> None:
    assert not is_app_file(PurePosixPath(path))


def test_local_settings_are_found_but_the_example_is_not(tmp_path: Path) -> None:
    (tmp_path / "web").mkdir()
    (tmp_path / ".env.example").write_text("", encoding="utf-8")
    (tmp_path / ".env").write_text("", encoding="utf-8")
    (tmp_path / "web" / ".env.local").write_text("", encoding="utf-8")

    found = find_local_settings(tmp_path)

    assert [path.relative_to(tmp_path).as_posix() for path in found] == [".env", "web/.env.local"]


# ── 함께 담는 프로그램의 파일 고르기 ─────────────────────────


@pytest.mark.parametrize(
    ("inside", "placed"),
    [
        ("pgsql/bin/postgres.exe", "bin/postgres.exe"),
        ("pgsql/bin/pg_ctl.exe", "bin/pg_ctl.exe"),
        ("pgsql/bin/initdb.exe", "bin/initdb.exe"),
        ("pgsql/bin/pg_dump.exe", "bin/pg_dump.exe"),
        ("pgsql/bin/pg_restore.exe", "bin/pg_restore.exe"),
        ("pgsql/bin/libpq.dll", "bin/libpq.dll"),
        ("pgsql/lib/plpgsql.dll", "lib/plpgsql.dll"),
        ("pgsql/share/postgres.bki", "share/postgres.bki"),
        ("pgsql/share/timezonesets/Default", "share/timezonesets/Default"),
    ],
)
def test_postgres_server_files_are_kept(inside: str, placed: str) -> None:
    assert choose_postgres_file(PurePosixPath(inside)) == PurePosixPath(placed)


@pytest.mark.parametrize(
    "inside",
    [
        "pgsql/bin/stackbuilder.exe",
        "pgsql/bin/pgbench.exe",
        "pgsql/pgAdmin 4/runtime/pgAdmin4.exe",
        "pgsql/doc/postgresql/html/index.html",
        "pgsql/include/libpq-fe.h",
        "pgsql/lib/libpq.lib",
        "pgsql/lib/pgxs/src/Makefile.global",
        "pgsql/share/locale/ko/LC_MESSAGES/postgres-17.mo",
        "pgsql/symbols/postgres.pdb",
        "other/bin/postgres.exe",
    ],
)
def test_postgres_extras_are_left_out(inside: str) -> None:
    assert choose_postgres_file(PurePosixPath(inside)) is None


def test_llama_bundle_keeps_server_libraries_and_license_flat() -> None:
    assert choose_llama_file(PurePosixPath("llama-server.exe")) == PurePosixPath("llama-server.exe")
    assert choose_llama_file(PurePosixPath("build/bin/ggml-cuda.dll")) == PurePosixPath(
        "ggml-cuda.dll"
    )
    assert choose_llama_file(PurePosixPath("cublas64_12.dll")) == PurePosixPath("cublas64_12.dll")
    assert choose_llama_file(PurePosixPath("LICENSE-curl")) == PurePosixPath("LICENSE-curl")
    assert choose_llama_file(PurePosixPath("llama-cli.exe")) is None
    assert choose_llama_file(PurePosixPath("llama-bench.exe")) is None


def test_components_are_pinned_with_https_and_sha256() -> None:
    assert DOWNLOADED_COMPONENTS
    for component in DOWNLOADED_COMPONENTS:
        assert component.url.startswith("https://")
        assert len(component.sha256) == 64
        assert component.version in component.url
        assert component.file_name.endswith(".zip")


def test_wake_model_is_pinned_and_named_like_the_default_model() -> None:
    # 함께 담는 폴더 이름이 기본 모델 이름과 같아야 에이전트가 찾습니다.
    assert WAKE_MODEL.folder == AgentWakeSettings.model_fields["model"].default
    names = {file.file_name for file in WAKE_MODEL.files}
    assert {"model.bin", "config.json", "tokenizer.json", "vocabulary.txt"} <= names
    for file in WAKE_MODEL.files:
        assert file.url.startswith("https://huggingface.co/")
        assert WAKE_MODEL.version in file.url
        assert len(file.sha256) == 64


# ── 내려받기와 풀기 ──────────────────────────────────────────


def _component(content: bytes) -> Component:
    return Component(
        name="sample",
        version="1.0",
        url="https://example.invalid/sample-1.0.zip",
        sha256=hashlib.sha256(content).hexdigest(),
        license="MIT",
        homepage="https://example.invalid",
    )


def test_fetch_reuses_a_cached_file_with_the_right_checksum(tmp_path: Path) -> None:
    content = b"already downloaded"
    cached = tmp_path / "sample-1.0.zip"
    cached.write_bytes(content)

    # 주소는 닿지 않는 곳이라, 다시 받으려 들면 실패합니다.
    assert fetch(_component(content), tmp_path) == cached
    assert sha256_of(cached) == hashlib.sha256(content).hexdigest()


def test_extract_takes_only_chosen_files(tmp_path: Path) -> None:
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("pgsql/bin/postgres.exe", b"server")
        bundle.writestr("pgsql/doc/readme.html", b"doc")
    target = tmp_path / "out"

    count = extract(archive, target, choose=choose_postgres_file)

    assert count == 1
    assert (target / "bin" / "postgres.exe").read_bytes() == b"server"
    assert not (target / "doc").exists()


def test_extract_refuses_paths_that_leave_the_folder(tmp_path: Path) -> None:
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../outside.txt", b"x")

    with pytest.raises(PackageBuildError):
        extract(archive, tmp_path / "out", choose=lambda path: path)
    assert not (tmp_path / "outside.txt").exists()


# ── 판 번호와 이름 ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("version", "expected"),
    [("0.1.0", "0.1.0.0"), ("1.2", "1.2.0.0"), ("0.2.0-rc1", "0.2.0.0"), ("1.2.3.4.5", "1.2.3.4")],
)
def test_file_version_has_four_numbers(version: str, expected: str) -> None:
    assert file_version(version) == expected


def test_installer_name_carries_the_version() -> None:
    assert installer_name("0.1.0") == "FridaySetup-0.1.0.exe"


def test_project_version_is_read_from_pyproject() -> None:
    version = read_project_version(PROJECT_ROOT)

    assert version.split(".")[0].isdigit()


def test_parts_run_in_build_order() -> None:
    assert choose_parts(skip=[], only=[]) == list(PART_NAMES)
    assert choose_parts(skip=["llama", "installer"], only=[])[-1] == "compile"
    assert choose_parts(skip=[], only=["installer", "launcher"]) == ["launcher", "installer"]
    assert PART_NAMES.index("vcruntime") > PART_NAMES.index("llama")
    assert PART_NAMES.index("wake-model") < PART_NAMES.index("installer")
    assert PART_NAMES[-1] == "installer"


def test_unknown_part_is_refused() -> None:
    with pytest.raises(PackageBuildError):
        choose_parts(skip=["nothing"], only=[])


# ── 라이선스 목록 ────────────────────────────────────────────


def test_python_license_prefers_the_expression() -> None:
    metadata = "Name: sample\nVersion: 1.0\nLicense-Expression: MIT\nLicense: other\n"

    assert read_python_license(metadata) == PackageNotice("sample", "1.0", "MIT")


def test_python_license_falls_back_to_classifiers_then_license() -> None:
    classified = (
        "Name: a\nVersion: 2\nClassifier: License :: OSI Approved :: BSD License\n"
        "Classifier: Programming Language :: Python\n"
    )
    stated = "Name: b\nVersion: 3\nLicense: Apache-2.0\n"
    missing = "Name: c\nVersion: 4\n"

    assert read_python_license(classified).license == "BSD License"
    assert read_python_license(stated).license == "Apache-2.0"
    assert read_python_license(missing).license == "UNKNOWN"


def test_python_license_known_only_from_its_file_is_filled_in() -> None:
    assert read_python_license("Name: clr_loader\nVersion: 0.2.10\n").license == "MIT"


def test_npm_license_is_read_and_helper_files_are_skipped() -> None:
    assert read_npm_license('{"name": "next", "version": "16.0.0", "license": "MIT"}') == (
        PackageNotice("next", "16.0.0", "MIT")
    )
    old_style = '{"name": "x", "version": "1", "license": {"type": "ISC"}}'
    assert read_npm_license(old_style) == PackageNotice("x", "1", "ISC")
    assert read_npm_license('{"type": "module"}') is None
    assert read_npm_license("not json") is None


def test_notices_list_every_package_and_bundled_program() -> None:
    text = render_notices(
        version="0.1.0",
        node_version="22.0.0",
        python_version="3.12.0",
        python_packages=[PackageNotice("fastapi", "1.0", "MIT")],
        npm_packages=[PackageNotice("next", "16.0.0", "MIT")],
    )

    assert "fastapi" in text
    assert "next" in text
    for component in DOWNLOADED_COMPONENTS:
        assert component.name in text
        assert component.version in text
    assert WAKE_MODEL.name in text
    assert WAKE_MODEL.license in text


# ── Visual C++ 런타임 ────────────────────────────────────────


def test_newest_runtime_folder_is_chosen(tmp_path: Path) -> None:
    for version in ("14.38.33135", "14.44.35112", "14.9.1"):
        folder = tmp_path / version / "x64" / "Microsoft.VC143.CRT"
        folder.mkdir(parents=True)
        (folder / "vcruntime140.dll").write_bytes(b"x")
    (tmp_path / "v143").mkdir()

    chosen = choose_runtime_folder(tmp_path)

    assert chosen is not None
    assert chosen.parent.parent.name == "14.44.35112"


def test_no_runtime_folder_gives_none(tmp_path: Path) -> None:
    assert choose_runtime_folder(tmp_path) is None


def test_only_missing_runtime_libraries_are_copied(tmp_path: Path) -> None:
    source = tmp_path / "crt"
    target = tmp_path / "bin"
    source.mkdir()
    target.mkdir()
    (source / "vcruntime140.dll").write_bytes(b"new")
    (source / "msvcp140.dll").write_bytes(b"new")
    (target / "VCRUNTIME140.dll").write_bytes(b"shipped")

    copied = copy_missing_libraries(source, target)

    assert copied == ["msvcp140.dll"]
    assert (target / "VCRUNTIME140.dll").read_bytes() == b"shipped"
    assert (target / "msvcp140.dll").read_bytes() == b"new"
