<#
.SYNOPSIS
    설치 파일을 조용히 설치하고, 프라이데이를 띄워 백엔드와 웹 화면이 답하는지 본 뒤 제거합니다.

.DESCRIPTION
    GitHub Actions의 package 워크플로가 부르는 설치 시험입니다. 쓰던 PC에서는 돌리지 마세요.
    설치 등록을 덮어쓰고, 시험으로 띄운 프라이데이를 강제로 끕니다.

    보는 것:
      1. 조용한 설치가 끝나고 필요한 파일이 놓이는지
      2. 함께 담은 프로그램(PostgreSQL, Node.js, llama-server)이 이 PC에서 뜨는지
      3. 처음 준비(.env, 내장 DB, 테이블)가 끝나는지, 함께 담은 내장 음성이 문장을 소리로 만드는지
      4. Friday.exe로 띄우면 백엔드와 웹 화면이 답하는지
      5. 강제로 끈 뒤 내장 DB 말고는 남은 프로세스가 없고, 다시 띄워도 뜨는지
      6. 조용한 제거가 남아 있던 내장 DB를 내리고, 프로그램 폴더를 비우고, 데이터 폴더는 남기는지

    마이크, 스피커, 표시 창, 트레이, 음성 서버는 시험 서버에 장치가 없어 환경변수로 끄고 띄웁니다.
    내장 음성은 스피커 없이도 소리를 만들 수 있어, 서버를 띄우지 않고 말해 보기(engines.tts --check)로 확인합니다.

.PARAMETER Installer
    설치 파일(FridaySetup-<판>.exe)의 위치

.PARAMETER WorkDir
    시험용 설치 폴더와 데이터 폴더를 둘 곳
#>
param(
    [Parameter(Mandatory = $true)] [string] $Installer,
    [Parameter(Mandatory = $true)] [string] $WorkDir
)

$ErrorActionPreference = 'Stop'

$InstallDir = Join-Path $WorkDir 'install'
$DataDir = Join-Path $WorkDir 'data'
$SetupLog = Join-Path $WorkDir 'setup.log'
$UninstallLog = Join-Path $WorkDir 'uninstall.log'
$StartTimeoutSeconds = 300
$StopTimeoutSeconds = 60
$UninstallTimeoutSeconds = 180

function Write-Step([string] $Message) {
    Write-Host ''
    Write-Host "== $Message"
}

# 설치 폴더 안의 프로그램으로 뜬 프로세스를 찾습니다.
function Get-InstalledProcess {
    Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($InstallDir, [System.StringComparison]::OrdinalIgnoreCase) }
}

# 데이터 폴더의 .env에서 값 하나를 읽습니다. 비밀 값은 읽지 않고 주소와 포트만 읽습니다.
function Get-EnvValue([string] $Name, [string] $Default) {
    $envFile = Join-Path $DataDir '.env'
    $line = Get-Content -LiteralPath $envFile -Encoding UTF8 | Where-Object { $_ -match "^$Name=" } | Select-Object -First 1
    if (-not $line) {
        return $Default
    }
    return $line.Substring($Name.Length + 1).Trim()
}

function Test-Url([string] $Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return $response.StatusCode -eq 200
    }
    catch {
        return $false
    }
}

# 로그의 끝을 보여 줍니다. 실패했을 때 원인을 찾는 데 씁니다.
function Show-Logs {
    $logDir = Join-Path $DataDir 'var\logs'
    if (-not (Test-Path -LiteralPath $logDir)) {
        return
    }
    foreach ($log in Get-ChildItem -LiteralPath $logDir -Filter '*.log') {
        Write-Host "---- $($log.Name) (끝 40줄)"
        Get-Content -LiteralPath $log.FullName -Tail 40 -Encoding UTF8
    }
}

# Friday.exe를 띄우고 백엔드와 웹 화면이 답할 때까지 기다립니다.
function Start-Friday {
    $friday = Start-Process -FilePath (Join-Path $InstallDir 'Friday.exe') -PassThru
    $deadline = (Get-Date).AddSeconds($StartTimeoutSeconds)
    $urls = $null

    while ((Get-Date) -lt $deadline) {
        if ($friday.HasExited) {
            throw "Friday.exe가 스스로 끝났습니다(부호 $($friday.ExitCode))."
        }
        # .env는 처음 준비가 끝나야 생기므로, 생긴 뒤에 주소를 읽습니다.
        if (-not $urls -and (Test-Path -LiteralPath (Join-Path $DataDir '.env'))) {
            $backendPort = Get-EnvValue 'FRIDAY_BACKEND_PORT' '8000'
            $webPort = Get-EnvValue 'FRIDAY_WEB_PORT' '3000'
            $urls = @("http://127.0.0.1:$backendPort/health/live", "http://127.0.0.1:$webPort/api/health/live")
        }
        if ($urls) {
            $ready = @($urls | Where-Object { Test-Url $_ })
            if ($ready.Count -eq $urls.Count) {
                Write-Host "백엔드와 웹 화면이 답합니다: $($urls -join ', ')"
                return $friday
            }
        }
        Start-Sleep -Seconds 3
    }
    throw "$StartTimeoutSeconds초 안에 백엔드와 웹 화면이 답하지 않았습니다."
}

# 프라이데이를 강제로 끄고(작업 관리자로 끝낸 것과 같은 상황), 딸린 프로세스가 사라지는지 봅니다.
# 내장 DB(postgres)는 작업 실행기에 묶여 있지 않아 남습니다. 다음에 띄울 때 그대로 쓰고, 제거할 때 내립니다.
function Stop-FridayHard($Friday) {
    & taskkill.exe /PID $Friday.Id /T /F | Out-Host
    $deadline = (Get-Date).AddSeconds($StopTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $left = @(Get-InstalledProcess | Where-Object { $_.ProcessName -ne 'postgres' })
        if ($left.Count -eq 0) {
            Write-Host '내장 DB 말고는 남은 프로세스가 없습니다.'
            return
        }
        Start-Sleep -Seconds 2
    }
    $names = ($left | ForEach-Object { "$($_.ProcessName)($($_.Id))" }) -join ', '
    throw "끈 뒤에도 프로세스가 남았습니다: $names"
}

function Assert-Program([string] $RelativePath, [string[]] $Arguments, [switch] $WarnOnly) {
    $program = Join-Path $InstallDir $RelativePath
    # 출력은 끝까지 받은 뒤에 보입니다(중간에 끊으면 프로그램이 함께 멈춥니다).
    $output = & $program @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    $output | Select-Object -Last 40 | Out-Host
    if ($exitCode -eq 0) {
        return
    }
    $message = "$RelativePath $($Arguments -join ' ')가 부호 $exitCode(으)로 끝났습니다."
    if ($WarnOnly) {
        Write-Host "::warning::$message"
        return
    }
    throw $message
}

New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null
$failed = $false

# 시험 서버에는 마이크, 스피커, 화면에 쓸 장치가 없어 그 부분은 끄고 띄웁니다. 데이터는 시험용 폴더에 둡니다.
$env:FRIDAY_DATA_DIR = $DataDir
$env:FRIDAY_AGENT_AUDIO_ENABLED = 'false'
$env:FRIDAY_AGENT_DISPLAY_ENABLED = 'false'
$env:FRIDAY_AGENT_STATUS_TRAY_ENABLED = 'false'
$env:FRIDAY_AGENT_STATUS_HOTKEYS_ENABLED = 'false'
$env:FRIDAY_SPEECH_SERVERS_STT_ENABLED = 'false'
$env:FRIDAY_SPEECH_SERVERS_TTS_ENABLED = 'false'
$env:FRIDAY_WATCH_FAILURE_DIALOG_ENABLED = 'false'

try {
    Write-Step '1. 조용한 설치'
    $setup = Start-Process -FilePath $Installer -Wait -PassThru -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', "/DIR=`"$InstallDir`"", "/LOG=`"$SetupLog`""
    )
    if ($setup.ExitCode -ne 0) {
        throw "설치가 부호 $($setup.ExitCode)(으)로 끝났습니다."
    }
    $required = @(
        'Friday.exe', 'friday-cli.exe', 'unins000.exe', 'version.txt',
        'app\scheduler\__main__.py', 'app\web\.next\BUILD_ID', 'app\.env.example',
        'runtime\python\python.exe', 'runtime\node\node.exe',
        'runtime\pgsql\bin\postgres.exe', 'runtime\pgsql\bin\pg_ctl.exe', 'runtime\pgsql\bin\initdb.exe',
        'runtime\pgsql\bin\pg_dump.exe', 'runtime\llama\llama-server.exe',
        'runtime\tts-model\supertonic-3\voice.bin', 'runtime\tts-model\supertonic-3\vocoder.int8.onnx',
        'licenses\FRIDAY-LICENSE.txt', 'licenses\THIRD-PARTY-NOTICES.txt', 'licenses\Supertonic-3.txt'
    )
    foreach ($relative in $required) {
        if (-not (Test-Path -LiteralPath (Join-Path $InstallDir $relative))) {
            throw "설치 폴더에 파일이 없습니다: $relative"
        }
    }
    $leaked = @(Get-ChildItem -LiteralPath $InstallDir -Recurse -Force -File -Filter '.env*' | Where-Object { $_.Name -ne '.env.example' })
    if ($leaked.Count -gt 0) {
        throw "설치 폴더에 설정 파일이 들어 있습니다: $($leaked.FullName -join ', ')"
    }
    Get-Content -LiteralPath (Join-Path $InstallDir 'version.txt') | Out-Host

    Write-Step '2. 함께 담은 프로그램이 뜨는지'
    Assert-Program 'runtime\python\python.exe' @('--version')
    Assert-Program 'runtime\node\node.exe' @('--version')
    Assert-Program 'runtime\pgsql\bin\postgres.exe' @('--version')
    Assert-Program 'runtime\pgsql\bin\pg_dump.exe' @('--version')
    # 시험 서버에는 NVIDIA 드라이버가 없어 llama-server가 뜨지 못할 수 있습니다. 그때는 경고로만 남깁니다.
    Assert-Program 'runtime\llama\llama-server.exe' @('--version') -WarnOnly

    Write-Step '3. 처음 준비 (friday-cli deploy prepare)'
    Assert-Program 'friday-cli.exe' @('deploy', 'prepare')
    foreach ($relative in @('.env', 'var\pgdata\PG_VERSION', 'var\storage')) {
        if (-not (Test-Path -LiteralPath (Join-Path $DataDir $relative))) {
            throw "데이터 폴더에 없습니다: $relative"
        }
    }

    Write-Step '3-1. 내장 음성으로 말해 보기 (friday-cli engines.tts --check)'
    # 함께 담은 모델을 올려 문장 하나를 소리로 만듭니다. 스피커는 쓰지 않습니다.
    Assert-Program 'friday-cli.exe' @('engines.tts', '--check')

    Write-Step '4. Friday.exe로 띄우기'
    $friday = Start-Friday

    Write-Step '5. 강제로 끄고 다시 띄우기'
    Stop-FridayHard $friday
    $friday = Start-Friday
    Stop-FridayHard $friday

    Write-Step '6. 조용한 제거'
    $uninstaller = Join-Path $InstallDir 'unins000.exe'
    Start-Process -FilePath $uninstaller -Wait -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$UninstallLog`""
    )
    # 제거 프로그램은 자신을 임시 폴더로 옮겨 일하므로, 폴더가 비워질 때까지 기다립니다.
    $deadline = (Get-Date).AddSeconds($UninstallTimeoutSeconds)
    while ((Test-Path -LiteralPath $InstallDir) -and ((Get-Date) -lt $deadline)) {
        Start-Sleep -Seconds 2
    }
    if (Test-Path -LiteralPath $InstallDir) {
        $leftovers = (Get-ChildItem -LiteralPath $InstallDir -Recurse -Force | Select-Object -First 20 -ExpandProperty FullName) -join "`n"
        throw "제거한 뒤에도 프로그램 폴더가 남았습니다:`n$leftovers"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $DataDir '.env'))) {
        throw '제거가 데이터 폴더를 지웠습니다. 데이터는 남아야 합니다.'
    }
    $left = @(Get-InstalledProcess)
    if ($left.Count -gt 0) {
        throw "제거한 뒤에도 프로세스가 남았습니다: $(($left | ForEach-Object { $_.ProcessName }) -join ', ')"
    }
    Write-Host '프로그램 폴더는 비워졌고 데이터 폴더는 남았습니다.'
}
catch {
    $failed = $true
    Write-Host "::error::설치 시험 실패: $($_.Exception.Message)"
    Show-Logs
    foreach ($log in @($SetupLog, $UninstallLog)) {
        if (Test-Path -LiteralPath $log) {
            Write-Host "---- $(Split-Path -Leaf $log) (끝 30줄)"
            Get-Content -LiteralPath $log -Tail 30
        }
    }
}
finally {
    # 시험으로 띄운 것만 정리합니다(설치 폴더 안의 프로그램으로 뜬 프로세스).
    Get-InstalledProcess | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
}

if ($failed) {
    exit 1
}
Write-Host ''
Write-Host '설치 시험을 통과했습니다.'
