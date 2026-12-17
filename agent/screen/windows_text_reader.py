"""
@file windows_text_reader.py
@description Windows에 든 글자 인식(Windows.Media.Ocr)으로 그림에서 글자 줄과 그 자리를 읽습니다.
@module agent.screen.windows_text_reader

카카오톡처럼 스스로 그린 창은 화면 요소를 거의 내놓지 않아, 모델이 누를 곳을 번호로 고를 수 없습니다.
그런 창에서 읽은 글자 줄을 화면 요소처럼 쓰게 합니다. Windows 런타임을 부르는 파이썬 꾸러미를 더 들이지 않으려고
PowerShell을 띄워 읽습니다(PowerShell이 뜨는 시간을 더해 한 번에 1초쯤).
"""

import base64
import contextlib
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from agent.screen.image_codec import encode_png
from agent.screen.ports import RawImage, TextLine, TextReader
from shared.protocol.host_control import ScreenRect

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10.0
# 콘솔 창을 띄우지 않고 PowerShell을 돌립니다(Windows에만 있는 값).
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# $Path(읽을 PNG)는 앞에 붙여 넘깁니다. 한 줄에 "왼쪽<탭>위<탭>너비<탭>높이<탭>글자"를 적습니다.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($operation, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if ($null -eq $engine) { exit 3 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) {
  $boxes = @($line.Words | ForEach-Object { $_.BoundingRect })
  $left = ($boxes | Measure-Object X -Minimum).Minimum
  $top = ($boxes | Measure-Object Y -Minimum).Minimum
  $right = ($boxes | ForEach-Object { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
  $bottom = ($boxes | ForEach-Object { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
  "{0}`t{1}`t{2}`t{3}`t{4}" -f [int]$left, [int]$top, [int]($right - $left), [int]($bottom - $top), $line.Text
}
"""


def parse_lines(output: str) -> list[TextLine]:
    """
    PowerShell이 적은 줄을 글자 줄로 옮깁니다. 모양이 틀린 줄은 건너뜁니다.

    @param output: "왼쪽<탭>위<탭>너비<탭>높이<탭>글자" 꼴의 줄들
    @returns: 읽은 글자 줄(그림 안의 자리)
    """
    lines: list[TextLine] = []
    for row in output.lstrip("\ufeff").splitlines():
        parts = row.split("\t", 4)
        if len(parts) != 5:
            continue
        try:
            left, top, width, height = (int(part) for part in parts[:4])
        except ValueError:
            continue
        text = parts[4].strip()
        if not text or width < 1 or height < 1 or left < 0 or top < 0:
            continue
        rect = ScreenRect(left=left, top=top, width=width, height=height)
        lines.append(TextLine(text=text, rect=rect))
    return lines


class WindowsTextReader:
    """Windows에 든 글자 인식으로 그림을 읽습니다."""

    def __init__(self, *, timeout_seconds: float = _TIMEOUT_SECONDS) -> None:
        """
        @param timeout_seconds: 한 번 읽기를 기다릴 최대 시간
        """
        self._timeout = timeout_seconds
        # PATH에서 찾지 않고 Windows 폴더의 PowerShell을 씁니다.
        windows = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        self._program = str(windows / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")

    def read(self, image: RawImage) -> list[TextLine]:
        """
        그림을 잠시 PNG로 적어 두고 PowerShell로 읽습니다.

        @raises OSError: PowerShell을 띄우지 못했거나, 제때 끝나지 않았거나, 실패했을 때
        """
        handle, path = tempfile.mkstemp(prefix="friday-ocr-", suffix=".png")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(encode_png(image))
            quoted = path.replace("'", "''")
            script = f"$Path = '{quoted}'\n{_SCRIPT}"
            encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            command = [self._program, "-NoProfile", "-NonInteractive", "-ExecutionPolicy"]
            command += ["Bypass", "-EncodedCommand", encoded]
            try:
                done = subprocess.run(  # noqa: S603 - 이 모듈이 만든 스크립트와 임시 파일만 넘깁니다.
                    command,
                    capture_output=True,
                    timeout=self._timeout,
                    creationflags=_NO_WINDOW,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise OSError("글자 인식이 제때 끝나지 않았습니다") from error
            if done.returncode != 0:
                raise OSError(f"글자 인식이 실패했습니다(종료 코드 {done.returncode})")
            return parse_lines(done.stdout.decode("utf-8", errors="replace"))
        finally:
            with contextlib.suppress(OSError):
                Path(path).unlink()


def build_text_reader() -> TextReader | None:
    """
    이 운영체제에서 그림의 글자를 읽는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(글자 요소를 덧붙이지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsTextReader()
    else:
        return None
