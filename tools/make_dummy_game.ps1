# make_dummy_game.ps1
# Creates a safe "fake game" process for testing: copies cmd.exe to dummy_game.exe
# and starts it. The image name looks like a real game, and force-killing it
# destroys nothing (it is only an empty console shell).
# Run:  powershell -NoProfile -ExecutionPolicy Bypass -File .\make_dummy_game.ps1
$ErrorActionPreference = 'Stop'

$src = Join-Path $env:SystemRoot 'System32\cmd.exe'
$dst = Join-Path $PSScriptRoot 'dummy_game.exe'

if (-not (Test-Path $src)) { throw "Not found: $src" }
Copy-Item -LiteralPath $src -Destination $dst -Force
Write-Host "[1/2] dummy_game.exe created at $dst"

$p = Start-Process -FilePath $dst `
    -ArgumentList '/k', 'title dummy_game', 'echo fake game running, safe to kill' `
    -PassThru -WindowStyle Minimized
Write-Host "[2/2] fake game started: dummy_game.exe (PID $($p.Id))"
Write-Host "Next: python game_timer.py --list"
