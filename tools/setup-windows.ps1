$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$root = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'AppData/Local/AI-Video-Studio'
$python = Join-Path $root 'venv/Scripts/python.exe'
$upstream = Join-Path $root 'OpenMontage'
$pin = (Get-Content -Raw (Join-Path $project 'versions.lock') | ConvertFrom-Json).repositories | Where-Object { $_.repository -eq 'https://github.com/OpenMontageInc/OpenMontage' }
if ($pin.commit -notmatch '^[a-f0-9]{40}$') { throw 'Invalid upstream pin' }
foreach ($command in 'git','py','ffmpeg','ffprobe') {Get-Command $command -ErrorAction Stop | Out-Null}
if (Test-Path -LiteralPath $root) {throw 'Existing directory detected. See docs/GUIDE.md before making changes.'}
function Confirm-Exit {if ($LASTEXITCODE -ne 0) {throw "Setup stopped with exit code $LASTEXITCODE. Inspect the partial installation before retrying."}}
& py -3.11 -m venv (Join-Path $root 'venv')
Confirm-Exit
& git init --quiet $upstream
Confirm-Exit
& git -C $upstream fetch --depth=1 https://github.com/OpenMontageInc/OpenMontage $pin.commit
Confirm-Exit
& git -C $upstream checkout --detach $pin.commit
Confirm-Exit
& $python -m pip install -r (Join-Path $project 'docs/phase2-requirements.lock')
Confirm-Exit
& $python -m pip check
Confirm-Exit
& $python -B (Join-Path $project 'tools/init_studio.py')
Confirm-Exit
& $python -B (Join-Path $project 'tools/reel_editor.py') doctor
Confirm-Exit
Write-Output 'Base setup finished. Check the model and engine report before editing.'
