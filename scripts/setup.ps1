# Check if running as Administrator
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "This script must be run as Administrator. Please re-run PowerShell as Administrator." -ForegroundColor Red
    exit 1
}

Write-Host "Starting Windows setup..." -ForegroundColor Yellow

$repoRoot = Split-Path -Parent $PSScriptRoot
$isArm64 = ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") -or ($env:PROCESSOR_ARCHITEW6432 -eq "ARM64")
$hasFailure = $false

function Test-Command($command) {
    try { Get-Command $command -ErrorAction Stop; return $true } catch { return $false }
}

function Find-SupportedPython312 {
    $candidates = @()
    $candidates += Get-Command python -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source }
    $candidates += "C:\Python312\python.exe"

    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (-not $candidate -or -not (Test-Path -LiteralPath $candidate)) {
            continue
        }
        $info = & $candidate -c "import sys, sysconfig; print(f'{sys.version_info[0]}.{sys.version_info[1]}|{sysconfig.get_platform()}')" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $info) {
            continue
        }
        $parts = ($info | Out-String).Trim().Split("|")
        # Pinned backend wheels currently publish win-amd64 binaries, not win-arm64.
        if ($parts[0] -eq "3.12" -and (-not $isArm64 -or $parts[1] -eq "win-amd64")) {
            return $candidate
        }
    }

    return $null
}

# try/catch does not see a native command's exit code, so turn unexpected non-zero codes into an error.
function Invoke-Native([scriptblock]$Command, [int[]]$AllowedExitCodes = @(0)) {
    $global:LASTEXITCODE = 0
    $previousErrorAction = $ErrorActionPreference
    $ErrorActionPreference = 'Stop'
    try {
        & $Command
    } finally {
        $ErrorActionPreference = $previousErrorAction
    }
    if ($AllowedExitCodes -notcontains $LASTEXITCODE) {
        throw "'$($Command.ToString().Trim())' failed with exit code $LASTEXITCODE"
    }
    if ($LASTEXITCODE -eq 3010) {
        Write-Host "Installation succeeded; a system reboot may be required (exit code 3010)." -ForegroundColor Yellow
    }
}

function Install-Chocolatey {
    Set-ExecutionPolicy Bypass -Scope Process -Force
    [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.ServicePointManager]::SecurityProtocol -bor 3072
    Invoke-Expression ((New-Object System.Net.WebClient).DownloadString('https://community.chocolatey.org/install.ps1'))
}

# ---- Install Chocolatey if not installed ----
if (-not (Test-Command choco)) {
    Write-Host "Chocolatey is not installed. Installing..." -ForegroundColor Yellow
    Install-Chocolatey
} else {
    Write-Host "Chocolatey is already installed." -ForegroundColor Green
}

# Refresh PATH environment variable
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

# ---- Install Visual Studio Build Tools (if not present) ----
# Rust and Python both run as x64 (emulated on Windows ARM64), so check for x64 MSVC and Windows SDK files.
$vsPath = "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC"
$x64BinCandidates = if ($isArm64) { @("Hostarm64\x64", "Hostx64\x64") } else { @("Hostx64\x64") }
function Find-VcToolsDir([string]$rootPath) {
    if (-not (Test-Path -LiteralPath $rootPath)) {
        return $null
    }
    $latestVersion = (Get-ChildItem -LiteralPath $rootPath -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1).Name
    if (-not $latestVersion) {
        return $null
    }
    return (Join-Path -Path $rootPath -ChildPath $latestVersion)
}

$vcToolsDir = Find-VcToolsDir $vsPath
$hasCl = $false
$hasX64Libs = $false
if ($vcToolsDir) {
    foreach ($binSubdir in $x64BinCandidates) {
        if (Test-Path -LiteralPath (Join-Path $vcToolsDir "bin\$binSubdir\cl.exe")) {
            $hasCl = $true
            break
        }
    }
    $hasX64Libs = Test-Path -LiteralPath (Join-Path $vcToolsDir "lib\x64\msvcrt.lib")
}

$sdkLibPath = "C:\Program Files (x86)\Windows Kits\10\Lib"
$hasSdk = $false
if (Test-Path -LiteralPath $sdkLibPath) {
    $sdkVersions = Get-ChildItem -LiteralPath $sdkLibPath -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending
    foreach ($sdkVersion in $sdkVersions) {
        $umLib = Join-Path $sdkVersion.FullName "um\x64\kernel32.lib"
        $ucrtLib = Join-Path $sdkVersion.FullName "ucrt\x64\ucrt.lib"
        if ((Test-Path -LiteralPath $umLib) -and (Test-Path -LiteralPath $ucrtLib)) {
            $hasSdk = $true
            break
        }
    }
}

if (-not $hasCl -or -not $hasX64Libs -or -not $hasSdk) {
    Write-Host "Installing Visual Studio Build Tools..." -ForegroundColor Yellow
    $vsOverride = "--wait --passive --add Microsoft.VisualStudio.Component.VC.Tools.x86.x64 --add Microsoft.VisualStudio.Component.Windows11SDK.22621"
    Invoke-Native { winget install Microsoft.VisualStudio.2022.BuildTools --force --override $vsOverride } @(0, 3010)
}

# ---- Check if Visual C++ Build Tools (cl.exe) are available ----
$vcToolsDir = Find-VcToolsDir $vsPath
if ($vcToolsDir) {
    $clBinDir = $null
    $clPath = $null
    foreach ($binSubdir in $x64BinCandidates) {
        $candidateDir = Join-Path -Path $vcToolsDir -ChildPath "bin\$binSubdir"
        $candidateCl = Join-Path -Path $candidateDir -ChildPath "cl.exe"
        if (Test-Path -LiteralPath $candidateCl) {
            $clBinDir = $candidateDir
            $clPath = $candidateCl
            break
        }
    }
    $hasMsvcX64Libs = Test-Path -LiteralPath (Join-Path $vcToolsDir "lib\x64\msvcrt.lib")

    if ($clPath -and $hasMsvcX64Libs) {
        Write-Host "Visual C++ Build Tools found at: $clPath" -ForegroundColor Green
        # Add to PATH if not already there
        $env:Path = "$clBinDir;$env:Path"
    } else {
        Write-Host "Visual C++ Build Tools (x64 cl.exe / msvcrt.lib) not found." -ForegroundColor Red
        Write-Host "Please open the Visual Studio Installer and ensure the 'Desktop development with C++' workload is installed:" -ForegroundColor Yellow
        Write-Host "   1. Open the Visual Studio Installer." -ForegroundColor Yellow
        Write-Host "   2. Choose 'Modify' on your Visual Studio Build Tools installation." -ForegroundColor Yellow
        Write-Host "   3. Ensure that the 'Desktop development with C++' workload is selected." -ForegroundColor Yellow
        $hasFailure = $true
    }
} else {
    Write-Host "Visual Studio Build Tools installation path not found." -ForegroundColor Red
    Write-Host "Please open the Visual Studio Installer and ensure the 'Desktop development with C++' workload is installed:" -ForegroundColor Yellow
    Write-Host "   1. Open the Visual Studio Installer." -ForegroundColor Yellow
    Write-Host "   2. Choose 'Modify' on your Visual Studio Build Tools installation." -ForegroundColor Yellow
    Write-Host "   3. Ensure that the 'Desktop development with C++' workload is selected." -ForegroundColor Yellow
    $hasFailure = $true
}

# ---- Install Rust if not installed ----
if (-not (Test-Command rustc)) {
    Write-Host "Installing Rust..." -ForegroundColor Yellow
    # Use the x86_64 toolchain (emulated on Windows ARM64) because ring 0.16.20 fails on aarch64-pc-windows-msvc.
    $rustupUrl = "https://win.rustup.rs/x86_64"
    Invoke-WebRequest $rustupUrl -OutFile rustup-init.exe
    .\rustup-init.exe -y
    $rustupExit = $LASTEXITCODE
    Remove-Item rustup-init.exe -ErrorAction SilentlyContinue
    if ($rustupExit -ne 0) {
        Write-Host "Failed to install Rust (exit code $rustupExit)." -ForegroundColor Red
        exit 1
    }
    
    # Update PATH for Rust
    $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
} else {
    Write-Host "Rust is already installed. Version: $(rustc --version)" -ForegroundColor Green
}

# ---- Install Node.js if not installed ----
if (-not (Test-Command node)) {
    Write-Host "Installing Node.js..." -ForegroundColor Yellow
    Invoke-Native { choco install nodejs-lts -y } @(0, 3010)
    
    # Refresh PATH for Node.js
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
} else {
    Write-Host "Node.js is already installed. Version: $(node --version)" -ForegroundColor Green
}

# ---- Install Python 3.12 directly (without pyenv) ----
$pythonExe = Find-SupportedPython312

if (-not $pythonExe) {
    Write-Host "Installing Python 3.12..." -ForegroundColor Yellow
    Invoke-Native { choco install python312 -y } @(0, 3010)
    
    # Refresh PATH for Python
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    
    # Verify Python installation
    $pythonExe = Find-SupportedPython312

    if ($pythonExe) {
        Write-Host "Python 3.12 is installed. Version: $(& $pythonExe --version)" -ForegroundColor Green
    } else {
        if ($isArm64) {
            Write-Host "Failed to locate an x64 (win-amd64) Python 3.12 installation. Please install x64 Python 3.12." -ForegroundColor Red
        } else {
            Write-Host "Failed to install Python 3.12. Please check your installation." -ForegroundColor Red
        }
        exit 1
    }
} else {
    Write-Host "Python 3.12 is already installed. Version: $(& $pythonExe --version)" -ForegroundColor Green
}

# ---- Install CMake if not installed ----
if (-not (Test-Command cmake)) {
    Write-Host "Installing CMake..." -ForegroundColor Yellow
    Invoke-Native { choco install cmake -y } @(0, 3010)
    
    # Refresh PATH for CMake
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
} else {
    Write-Host "CMake is already installed. Version: $(cmake --version)" -ForegroundColor Green
}

# ---- Set up the frontend ----
Write-Host "Setting up frontend..." -ForegroundColor Yellow
try {
    Set-Location -LiteralPath (Join-Path $repoRoot "frontend") -ErrorAction Stop
    Invoke-Native { npm install }
    
    Set-Location -LiteralPath ".\src-tauri\" -ErrorAction Stop
    Invoke-Native { cargo build }
    
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    Write-Host "Frontend setup completed successfully." -ForegroundColor Green
} catch {
    Write-Host "Error setting up frontend: $_" -ForegroundColor Red
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    exit 1
}

# ---- Set up the backend using Python 3.12 ----
Write-Host "Setting up backend..." -ForegroundColor Yellow
try {
    Set-Location -LiteralPath (Join-Path $repoRoot "backend") -ErrorAction Stop
    
    # Create virtual environment
    Invoke-Native { & $pythonExe -m venv .env }
    
    # Activate virtual environment and install dependencies
    .\.env\Scripts\Activate.ps1
    Invoke-Native { python -m pip install --upgrade pip }
    Invoke-Native { python -m pip install -r requirements.txt }
    # Pinned linters, including mypy, so the pre-commit hooks match CI
    Invoke-Native { python -m pip install -r requirements-lint.txt }
    deactivate
    
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    
    Write-Host "Backend setup completed successfully." -ForegroundColor Green
} catch {
    Write-Host "Error setting up backend: $_" -ForegroundColor Red
    if (Get-Command deactivate -ErrorAction SilentlyContinue) { deactivate }
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    exit 1
}

# ---- Set up the sync-microservice using Python 3.12 ----
Write-Host "Setting up sync-microservice..." -ForegroundColor Yellow
try {
    Set-Location -LiteralPath (Join-Path $repoRoot "sync-microservice") -ErrorAction Stop
    
    # Create virtual environment
    Invoke-Native { & $pythonExe -m venv .sync-env }
    
    # Activate virtual environment and install dependencies
    .\.sync-env\Scripts\Activate.ps1
    Invoke-Native { python -m pip install --upgrade pip }
    Invoke-Native { python -m pip install -r requirements.txt }
    deactivate
    
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    
    Write-Host "Sync-microservice setup completed successfully." -ForegroundColor Green
} catch {
    Write-Host "Error setting up sync-microservice: $_" -ForegroundColor Red
    if (Get-Command deactivate -ErrorAction SilentlyContinue) { deactivate }
    Set-Location -LiteralPath $repoRoot -ErrorAction Stop
    exit 1
}

if ($hasFailure) {
    Write-Host "Windows setup completed with errors." -ForegroundColor Red
    exit 1
}

Write-Host "Windows setup complete!" -ForegroundColor Green
Write-Host "Please restart your computer to ensure all changes take effect." -ForegroundColor Yellow
