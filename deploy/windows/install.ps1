<#
.SYNOPSIS
    프라이데이를 이 PC에 설치하거나, 설치가 되어 있는지 점검합니다.

.DESCRIPTION
    Python 의존성을 맞춘 뒤 설치 단계의 목록(python -m deploy)을 돌립니다.
    단계의 내용과 준비물은 docs/install.md에 있습니다.

.PARAMETER Check
    바꾸지 않고, 설치가 되어 있는지만 봅니다.

.PARAMETER Skip
    건너뛸 단계의 이름. 쉼표로 잇습니다(예: autostart,power). 목록은 -List로 봅니다.

.PARAMETER List
    설치 단계의 목록을 봅니다.

.PARAMETER ResetDbPassword
    DB 계정이 이미 있으면 암호를 .env의 값으로 바꿉니다.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1 -Check
#>
param(
    [switch]$Check,
    [switch]$List,
    # PowerShell 안에서 .\install.ps1 -Skip a,b로 부르면 배열로 오고, -File로 부르면 "a,b" 한 줄로 옵니다.
    [string[]]$Skip = @(),
    [switch]$ResetDbPassword
)

$ErrorActionPreference = "Stop"

# 저장소 루트에서 돌립니다. 이 파일은 deploy\windows 안에 있습니다.
$repositoryRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $repositoryRoot

# 1) uv가 있어야 나머지를 할 수 있습니다.
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv를 찾지 못했습니다. docs/install.md의 '준비물'을 보고 설치한 뒤 다시 실행하세요."
    exit 1
}

# 2) Python 의존성을 잠금 파일대로 맞춥니다. 개발용 도구는 깔지 않습니다.
uv sync --locked --no-dev
if ($LASTEXITCODE -ne 0) {
    Write-Host "Python 의존성을 설치하지 못했습니다."
    exit $LASTEXITCODE
}

# 3) 설치 단계의 목록을 돌립니다.
$command = "install"
if ($Check) { $command = "check" }
if ($List) { $command = "list" }

$arguments = @("run", "--no-sync", "python", "-m", "deploy", $command)
if ($command -eq "install") {
    if ($Skip) { $arguments += @("--skip", ($Skip -join ",")) }
    if ($ResetDbPassword) { $arguments += "--reset-db-password" }
}

uv @arguments
exit $LASTEXITCODE
