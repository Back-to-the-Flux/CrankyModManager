<#
  Adds Desktop and Start menu shortcuts for Cranky ModManager.

      Right-click > Run with PowerShell, or:  powershell -ExecutionPolicy Bypass -File install.ps1

  With "Cranky ModManager.exe" in this folder (the normal download) nothing else is needed.
  Running from source instead, it sets up Python first: uv if it's installed (makes .venv here
  with Pillow), otherwise Python's own pip. Run it again any time, for example after moving the folder.
#>
param([switch]$NoShortcuts)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$name = "Cranky ModManager"

function Find-Pythonw {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        Write-Host "Setting up with uv..."
        Push-Location $root
        try {
            uv sync --quiet
            if ($LASTEXITCODE -ne 0) { uv sync --quiet --native-tls }
            if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
        } finally { Pop-Location }
        $p = Join-Path $root ".venv\Scripts\pythonw.exe"
        if (Test-Path $p) { return $p }
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
    if (-not $py) { throw "Python 3.11 or newer is needed: https://www.python.org/downloads/" }
    $exe = & $py.Source -c "import sys; print(sys.executable)"
    $ver = & $py.Source -c "import sys; print(sys.version_info >= (3, 11))"
    if ($ver -ne "True") { throw "Python 3.11 or newer is needed (found $exe)." }
    Write-Host "Setting up with $exe ..."
    & $exe -m pip install --user --quiet --disable-pip-version-check "pillow>=10"
    if ($LASTEXITCODE -ne 0) { Write-Warning "Pillow didn't install: mod pictures won't show, everything else works." }
    $w = Join-Path (Split-Path $exe) "pythonw.exe"
    if (Test-Path $w) { return $w }
    return $exe
}

$appExe = Join-Path $root "$name.exe"
if (Test-Path $appExe) {
    $target, $arguments = $appExe, ""
} else {
    $target, $arguments = (Find-Pythonw), "`"$(Join-Path $root "$name.pyw")`""
}

if (-not $NoShortcuts) {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($dir in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
        $lnk = $shell.CreateShortcut((Join-Path $dir "$name.lnk"))
        $lnk.TargetPath = $target
        $lnk.Arguments = $arguments
        $lnk.WorkingDirectory = $root
        $lnk.Description = "Mod manager for Dragon's Dogma 2"
        $lnk.Save()
    }
    Write-Host "Shortcuts added to the Desktop and Start menu."
}

Write-Host ""
Write-Host "Done. Open $name from its shortcut. The first start asks where the game is and"
Write-Host "whether to take over the mods Fluffy Mod Manager installed."
