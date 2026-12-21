"""
@file notices.py
@description 설치 파일 만들기 — 함께 담은 구성 요소의 라이선스 글과 목록(THIRD-PARTY-NOTICES.txt)을 만듭니다.
@module deploy.package.notices

프라이데이는 GPL-3.0-or-later입니다. 함께 담는 프로그램과 라이브러리는 각자의 라이선스를 따르므로,
무엇을 어느 판으로 담았고 라이선스가 무엇인지 설치 폴더의 `licenses/`에 남깁니다.
Python 패키지와 npm 패키지의 라이선스 글은 각 패키지의 폴더에 그대로 들어 있습니다.
"""

import json
import shutil
from dataclasses import dataclass
from email.parser import HeaderParser
from pathlib import Path

from deploy.package.components import DOWNLOADED_COMPONENTS, TTS_MODEL, WAKE_MODEL
from deploy.package.context import BuildContext

PROJECT_NAME = "FRIDAY"
PROJECT_LICENSE = "GPL-3.0-or-later"
PROJECT_SOURCE = "https://github.com/kimhershey/friday"
NOTICES_NAME = "THIRD-PARTY-NOTICES.txt"
_PROJECT_LICENSE_NAME = "FRIDAY-LICENSE.txt"
# 내장 음성의 모델(Supertonic 3)의 라이선스 글을 둔 파일. `licenses` 폴더에 있습니다.
TTS_MODEL_LICENSE_NAME = "Supertonic-3.txt"
_LICENSE_TEXTS_FOLDER = Path(__file__).resolve().parent / "licenses"
_UNKNOWN = "UNKNOWN"
_LICENSE_CLASSIFIER = "License :: "
_OSI_PREFIX = "OSI Approved :: "
# 라이선스의 글 전체를 적어 둔 패키지는 이름으로 줄여 적습니다.
_LONGEST_LICENSE_NAME = 80
_ENCODING = "utf-8"
# METADATA에 라이선스의 이름이 없는 패키지. 패키지에 든 LICENSE 파일을 읽어 확인한 값입니다.
_KNOWN_LICENSES = {"clr-loader": "MIT"}


@dataclass(frozen=True, order=True)
class PackageNotice:
    """
    함께 담은 패키지 하나.

    @param name: 패키지의 이름
    @param version: 판
    @param license: 라이선스의 이름. 패키지가 적어 두지 않았으면 `UNKNOWN`
    """

    name: str
    version: str
    license: str


def read_python_license(metadata_text: str) -> PackageNotice:
    """
    Python 패키지의 METADATA에서 이름, 판, 라이선스를 읽습니다.

    @param metadata_text: `*.dist-info/METADATA`의 내용
    @returns: 패키지 하나의 기록
    """
    metadata = HeaderParser().parsestr(metadata_text)
    name = str(metadata.get("Name", _UNKNOWN))
    version = str(metadata.get("Version", _UNKNOWN))

    # 1) 새 방식(License-Expression)이 있으면 그것을 씁니다.
    expression = str(metadata.get("License-Expression", "")).strip()
    if expression:
        return PackageNotice(name, version, expression)

    # 2) 분류(Classifier)의 라이선스
    classified = [
        str(value)[len(_LICENSE_CLASSIFIER) :].removeprefix(_OSI_PREFIX)
        for value in metadata.get_all("Classifier", [])
        if str(value).startswith(_LICENSE_CLASSIFIER)
    ]
    if classified:
        return PackageNotice(name, version, " / ".join(sorted(set(classified))))

    # 3) 옛 방식(License). 글 전체를 적어 둔 경우는 첫 줄만 봅니다.
    stated = str(metadata.get("License", "")).strip()
    lines = stated.splitlines()
    first_line = lines[0].strip() if lines else ""
    if first_line and len(first_line) <= _LONGEST_LICENSE_NAME:
        return PackageNotice(name, version, first_line)

    # 4) 라이선스를 파일로만 넣어 둔 패키지는 확인해 적어 둔 값을 씁니다.
    known = _KNOWN_LICENSES.get(name.lower().replace("_", "-"), _UNKNOWN)
    return PackageNotice(name, version, known)


def collect_python_notices(python_dir: Path) -> list[PackageNotice]:
    """
    옮긴 Python에 설치된 패키지의 목록을 만듭니다.

    @param python_dir: 옮긴 Python의 폴더
    @returns: 이름순의 목록
    """
    notices = {
        read_python_license(path.read_text(encoding=_ENCODING, errors="replace"))
        for path in python_dir.rglob("*.dist-info/METADATA")
    }
    return sorted(notices, key=lambda notice: notice.name.lower())


def read_npm_license(manifest_text: str) -> PackageNotice | None:
    """
    npm 패키지의 package.json에서 이름, 판, 라이선스를 읽습니다.

    @param manifest_text: `package.json`의 내용
    @returns: 패키지 하나의 기록. 이름이나 판이 없는 파일(패키지 안의 보조 파일)이면 None
    """
    try:
        manifest = json.loads(manifest_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(manifest, dict):
        return None
    name = manifest.get("name")
    version = manifest.get("version")
    if not isinstance(name, str) or not isinstance(version, str):
        return None

    stated = manifest.get("license")
    if isinstance(stated, dict):
        stated = stated.get("type")
    license_name = stated if isinstance(stated, str) and stated else _UNKNOWN
    return PackageNotice(name, version, license_name)


def collect_npm_notices(node_modules: Path) -> list[PackageNotice]:
    """
    옮긴 웹 화면의 의존성 목록을 만듭니다.

    @param node_modules: `node_modules` 폴더
    @returns: 이름순의 목록
    """
    notices: set[PackageNotice] = set()
    for manifest_path in node_modules.rglob("package.json"):
        # 패키지의 루트에 있는 package.json만 셉니다(`node_modules/이름` 또는 `node_modules/@묶음/이름`).
        package_dir = manifest_path.parent
        parent = package_dir.parent
        is_plain = parent.name == "node_modules"
        is_scoped = parent.name.startswith("@") and parent.parent.name == "node_modules"
        if not (is_plain or is_scoped):
            continue
        notice = read_npm_license(manifest_path.read_text(encoding=_ENCODING, errors="replace"))
        if notice is not None:
            notices.add(notice)
    return sorted(notices, key=lambda notice: notice.name.lower())


def _table(notices: list[PackageNotice]) -> list[str]:
    """패키지의 목록을 줄마다 `이름 판 — 라이선스`로 적습니다."""
    return [f"  {notice.name} {notice.version} — {notice.license}" for notice in notices]


def render_notices(
    *,
    version: str,
    node_version: str,
    python_version: str,
    python_packages: list[PackageNotice],
    npm_packages: list[PackageNotice],
) -> str:
    """
    구성 요소의 목록을 글로 만듭니다.

    @param version: 프라이데이의 판
    @param node_version: 함께 담은 Node.js의 판
    @param python_version: 함께 담은 Python의 판
    @param python_packages: Python 패키지의 목록
    @param npm_packages: npm 패키지의 목록
    @returns: THIRD-PARTY-NOTICES.txt의 내용
    """
    lines = [
        f"{PROJECT_NAME} {version}",
        "=" * 60,
        "",
        f"{PROJECT_NAME} is free software, licensed under {PROJECT_LICENSE}.",
        f"The license text is in {_PROJECT_LICENSE_NAME} in this folder.",
        f"Source code: {PROJECT_SOURCE} (tag v{version})",
        "",
        "This installation also contains the programs and libraries listed below.",
        "Each one is the work of its own authors and is covered by its own license.",
        "",
        "Bundled programs",
        "-" * 60,
        f"  Python {python_version} (python-build-standalone) — PSF-2.0",
        "    https://www.python.org/  /  https://github.com/astral-sh/python-build-standalone",
        f"  Node.js {node_version} — MIT (see runtime\\node\\LICENSE)",
        "    https://nodejs.org/",
    ]
    for component in DOWNLOADED_COMPONENTS:
        lines.append(f"  {component.name} {component.version} — {component.license}")
        lines.append(f"    {component.homepage}")
    # 함께 담은 모델(호출어를 가리는 Whisper 모델).
    lines.append(f"  {WAKE_MODEL.name} {WAKE_MODEL.version} — {WAKE_MODEL.license}")
    lines.append(f"    {WAKE_MODEL.homepage}")
    # 내장 음성의 모델. 쓰임새의 제한이 있는 라이선스라 받는 사람에게 알려야 합니다.
    lines.append(f"  {TTS_MODEL.name} {TTS_MODEL.version} — {TTS_MODEL.license}")
    lines.append(f"    {TTS_MODEL.homepage}")
    lines += [
        "",
        "Notice about the built-in voice model",
        "-" * 60,
        f"The built-in voice ({TTS_MODEL.name}, runtime\\tts-model) is licensed by Supertone Inc.",
        "under the BigScience Open RAIL-M License. Its use is subject to the use restrictions in",
        f"Attachment A of that license (paragraph 5). The full license text is in {TTS_MODEL_LICENSE_NAME}",
        "in this folder. Among other things, you may not use the voice to impersonate others without",
        "their consent, and you may not publish generated speech without disclosing that it is",
        "machine generated. The model files are the int8-quantized export published by the",
        "sherpa-onnx project (a modified form of the original Supertonic 3 weights), copied without",
        "further changes.",
    ]
    lines += [
        "",
        "Python packages (runtime\\python\\Lib\\site-packages)",
        "-" * 60,
        "The license text of each package is in its *.dist-info folder.",
        *_table(python_packages),
        "",
        "npm packages (app\\web\\node_modules)",
        "-" * 60,
        "The license text of each package is in its own folder.",
        *_table(npm_packages),
        "",
    ]
    return "\n".join(lines)


async def stage_licenses(context: BuildContext, *, node_version: str, python_version: str) -> None:
    """
    라이선스 글과 구성 요소의 목록을 런타임 패키지에 둡니다.

    @param context: 빌드의 환경
    @param node_version: 함께 담은 Node.js의 판
    @param python_version: 함께 담은 Python의 판
    """
    target = context.layout.licenses
    target.mkdir(parents=True, exist_ok=True)

    # 1) 프라이데이의 라이선스와, 따로 적어 둔 구성 요소의 라이선스 글
    shutil.copy2(context.repo_root / "LICENSE", target / _PROJECT_LICENSE_NAME)
    for text in sorted(_LICENSE_TEXTS_FOLDER.glob("*.txt")):
        shutil.copy2(text, target / text.name)

    # 2) 패키지의 목록
    python_packages = collect_python_notices(context.layout.python)
    npm_packages = collect_npm_notices(context.layout.web / "node_modules")
    notices = render_notices(
        version=context.version,
        node_version=node_version,
        python_version=python_version,
        python_packages=python_packages,
        npm_packages=npm_packages,
    )
    (target / NOTICES_NAME).write_text(notices, encoding=_ENCODING)

    unknown = [n.name for n in (*python_packages, *npm_packages) if n.license == _UNKNOWN]
    context.say(
        f"라이선스 목록을 만들었습니다(Python {len(python_packages)}개, npm {len(npm_packages)}개)."
    )
    if unknown:
        context.say(f"라이선스를 읽지 못한 패키지: {', '.join(unknown)}")
