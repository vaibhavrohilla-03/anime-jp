# Install or update anime-jp and all of its prerequisites (everything except the
# Jimaku API token) on Windows 10/11 using the built-in winget package manager.
$ErrorActionPreference = "Continue"

$repoUrl = if ($env:ANIME_JP_REPO) { $env:ANIME_JP_REPO } else { "git+https://github.com/vaibhavrohilla-03/anime-jp.git" }
$pythonVersion = if ($env:ANIME_JP_PYTHON) { $env:ANIME_JP_PYTHON } else { "3.12" }

function Write-Step([string]$Message) {
    Write-Host "==> $Message"
}

function Fail([string]$Message) {
    Write-Host "anime-jp installer: $Message" -ForegroundColor Red
    exit 1
}

function Update-ProcessPath {
    $parts = @()
    foreach ($scope in @("Machine", "User")) {
        $value = [Environment]::GetEnvironmentVariable("Path", $scope)
        if ($value) { $parts += ($value -split ';') }
    }
    if ($env:Path) { $parts += ($env:Path -split ';') }
    $seen = @{}
    $clean = @()
    foreach ($p in $parts) {
        $t = $p.Trim()
        if ($t -and -not $seen.ContainsKey($t.ToLowerInvariant())) {
            $seen[$t.ToLowerInvariant()] = $true
            $clean += $t
        }
    }
    $env:Path = $clean -join ';'
}

function Add-UserPathEntry([string]$Dir) {
    if (-not $Dir) { return }
    $normalized = $Dir.Trim().TrimEnd('\')
    $current = [Environment]::GetEnvironmentVariable("Path", "User")
    $entries = @()
    if ($current) { $entries = @($current -split ';' | Where-Object { $_ -and $_.Trim() }) }
    $found = $false
    foreach ($entry in $entries) {
        if ($entry.Trim().TrimEnd('\').ToLowerInvariant() -eq $normalized.ToLowerInvariant()) { $found = $true }
    }
    if (-not $found) {
        $entries += $normalized
        [Environment]::SetEnvironmentVariable("Path", ($entries -join ';'), "User")
    }
    $inProcess = $false
    foreach ($entry in @($env:Path -split ';')) {
        if ($entry.Trim().TrimEnd('\').ToLowerInvariant() -eq $normalized.ToLowerInvariant()) { $inProcess = $true }
    }
    if (-not $inProcess) { $env:Path = "$normalized;$env:Path" }
}

function Ensure-WingetApp([string]$Command, [string]$Id, [string]$Name) {
    if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
    Write-Step "Installing $Name via winget ($Id)..."
    & winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
    if ($LASTEXITCODE -ne 0) {
        # Older winget builds may not support --disable-interactivity.
        & winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { Fail "winget could not install $Name ($Id)" }
    }
    Update-ProcessPath
    if (-not (Get-Command $Command -ErrorAction SilentlyContinue)) {
        Fail "$Name was installed by winget but '$Command' is not on PATH yet. Open a new terminal and rerun this script."
    }
}

function Test-Command([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

Update-ProcessPath
$localBin = Join-Path $env:USERPROFILE ".local\bin"
Add-UserPathEntry $localBin

if (-not (Test-Command "winget")) {
    Fail "winget is required. Install 'App Installer' from https://apps.microsoft.com/detail/9nblggh4nns1 and rerun this script, or use Docker: https://github.com/vaibhavrohilla-03/anime-jp#docker"
}

Ensure-WingetApp "fzf" "junegunn.fzf" "fzf"
Ensure-WingetApp "mpv" "shinchiro.mpv" "mpv"
Ensure-WingetApp "ffmpeg" "Gyan.FFmpeg" "FFmpeg (ffmpeg + ffprobe)"

# --- Node.js >= 22 ----------------------------------------------------------
$nodeMajor = 0
if (Test-Command "node") {
    $nodeVersion = (& node --version 2>$null)
    if ($nodeVersion) {
        try { $nodeMajor = [int](($nodeVersion.TrimStart('v').Split('.')[0])) } catch { $nodeMajor = 0 }
    }
}
if ($nodeMajor -lt 22) {
    if (Test-Command "node") {
        Write-Step "Upgrading Node.js (found v$nodeMajor, need >= 22) via winget..."
        & winget upgrade --id OpenJS.NodeJS.LTS --exact --silent --accept-package-agreements --accept-source-agreements
        Update-ProcessPath
        if (Test-Command "node") {
            $nodeVersion = (& node --version 2>$null)
            if ($nodeVersion) {
                try { $nodeMajor = [int](($nodeVersion.TrimStart('v').Split('.')[0])) } catch { $nodeMajor = 0 }
            }
        }
        if ($nodeMajor -lt 22) {
            Ensure-WingetApp "node" "OpenJS.NodeJS.LTS" "Node.js LTS"
        }
    } else {
        Ensure-WingetApp "node" "OpenJS.NodeJS.LTS" "Node.js LTS"
    }
}
if (-not (Test-Command "node")) { Fail "Node.js was not installed. Open a new terminal and rerun this script." }
$nodeVersion = (& node --version 2>$null)
if ($nodeVersion) {
    try { $nodeMajor = [int](($nodeVersion.TrimStart('v').Split('.')[0])) } catch { $nodeMajor = 0 }
}
if ($nodeMajor -lt 22) {
    Fail "Node.js >= 22 is required, but found $nodeVersion. Update Node.js LTS with winget and rerun this script."
}

# --- npm + webtorrent-cli ----------------------------------------------------
$npmExe = $null
$npmCmd = Get-Command "npm.cmd" -ErrorAction SilentlyContinue
if ($npmCmd) { $npmExe = $npmCmd.Source }
if (-not $npmExe) {
    $npmCmd = Get-Command "npm" -ErrorAction SilentlyContinue
    if ($npmCmd) {
        $npmExe = $npmCmd.Source
        if ($npmExe -like "*.ps1") {
            $candidate = Join-Path (Split-Path $npmExe) "npm.cmd"
            if (Test-Path $candidate) { $npmExe = $candidate }
        }
    }
}
if (-not $npmExe) {
    $candidate = Join-Path $env:ProgramFiles "nodejs\npm.cmd"
    if (Test-Path $candidate) { $npmExe = $candidate; $env:Path = "$(Split-Path $candidate);$env:Path" }
}
if (-not $npmExe) { Fail "npm was not found after installing Node.js. Open a new terminal and rerun this script." }

$npmPrefix = (& $npmExe prefix -g | Out-String).Trim()
if ($npmPrefix) { Add-UserPathEntry $npmPrefix }

$webtorrentCmd = Get-Command "webtorrent.cmd" -ErrorAction SilentlyContinue
if (-not $webtorrentCmd) {
    Write-Step "Installing webtorrent-cli with npm..."
    # --ignore-scripts avoids a broken transitive preinstall hook (ip-set's
    # only-allow pnpm check); rebuild the one native module that is actually needed.
    & $npmExe install -g --ignore-scripts webtorrent-cli@6.0.1
    if ($LASTEXITCODE -ne 0) { Fail "npm could not install webtorrent-cli" }
    $npmRoot = (& $npmExe root -g | Out-String).Trim()
    $webtorrentDir = Join-Path $npmRoot "webtorrent-cli"
    & $npmExe rebuild --prefix $webtorrentDir node-datachannel
    if ($LASTEXITCODE -ne 0) { Fail "could not build webtorrent's node-datachannel module" }
    Update-ProcessPath
    Add-UserPathEntry $npmPrefix
}
$webtorrentCmd = Get-Command "webtorrent.cmd" -ErrorAction SilentlyContinue
if (-not $webtorrentCmd) {
    $candidate = Join-Path $npmPrefix "webtorrent.cmd"
    if (Test-Path $candidate) {
        Add-UserPathEntry $npmPrefix
    } else {
        Fail "webtorrent was installed but is not on PATH. Open a new terminal and rerun this script."
    }
}
$webtorrentExe = if ($webtorrentCmd) { $webtorrentCmd.Source } else { Join-Path $npmPrefix "webtorrent.cmd" }
& $webtorrentExe --version | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "webtorrent failed to start" }

# --- uv + Python tools -------------------------------------------------------
Update-ProcessPath
if (-not (Test-Command "uv")) {
    Ensure-WingetApp "uv" "astral-sh.uv" "uv (Python tool runner)"
}
$uvExe = (Get-Command "uv").Source
Add-UserPathEntry $localBin
Write-Step "Installing Python $pythonVersion, anime-jp, jimaku-dl and ffsubsync with uv..."
& $uvExe python install $pythonVersion
if ($LASTEXITCODE -ne 0) { Fail "uv could not install Python $pythonVersion" }
& $uvExe tool install --force --python $pythonVersion $repoUrl
if ($LASTEXITCODE -ne 0) { Fail "uv could not install anime-jp" }
& $uvExe tool install --force --python $pythonVersion jimaku-dl
if ($LASTEXITCODE -ne 0) { Fail "uv could not install jimaku-dl" }
& $uvExe tool install --force --python $pythonVersion ffsubsync
if ($LASTEXITCODE -ne 0) { Fail "uv could not install ffsubsync" }
& $uvExe tool update-shell 2>$null | Out-Null
Add-UserPathEntry $localBin
Update-ProcessPath
Add-UserPathEntry $localBin

# --- verify ------------------------------------------------------------------
$missing = @()
foreach ($tool in @("anime-jp", "fzf", "mpv", "webtorrent", "jimaku-dl")) {
    if (-not (Test-Command $tool)) { $missing += $tool }
}
if ($missing.Count -gt 0) {
    Fail ("these required commands are still missing after installation: " + ($missing -join ", ") + ". Open a new terminal and check PATH.")
}
foreach ($tool in @("ffmpeg", "ffprobe", "ffsubsync")) {
    if (-not (Test-Command $tool)) { Write-Warning "anime-jp installer: $tool was not found on PATH (optional, but recommended)" }
}

& anime-jp help | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "'anime-jp help' failed" }

Write-Host ""
Write-Host "Installed anime-jp and its prerequisites:"
Write-Host "  anime-jp:   $((Get-Command anime-jp).Source)"
Write-Host "  fzf:        $((Get-Command fzf).Source)"
Write-Host "  mpv:        $((Get-Command mpv).Source)"
Write-Host "  webtorrent: $webtorrentExe"
Write-Host "  jimaku-dl:  $((Get-Command jimaku-dl).Source)"
Write-Host "  Node.js:    $nodeVersion"
Write-Host ""
Write-Host "Next: get a Jimaku token at https://jimaku.cc -> Settings -> API, then set:"
Write-Host '  $env:JIMAKU_API_TOKEN = "your-token-here"'
Write-Host "(see the README for persisting it; Windows Terminal is recommended.) Open a new terminal if 'anime-jp' is not found."
