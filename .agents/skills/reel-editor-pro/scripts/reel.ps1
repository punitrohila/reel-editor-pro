$ErrorActionPreference = 'Stop'
$entryScript = Get-Item -LiteralPath $PSCommandPath -Force
while ($entryScript.LinkType) { $entryScript = Get-Item -LiteralPath (@($entryScript.Target)[0]) -Force }
$scriptsDir = $entryScript.Directory
while ($scriptsDir.LinkType) { $scriptsDir = Get-Item -LiteralPath (@($scriptsDir.Target)[0]) -Force }
$skill = $scriptsDir.Parent
while ($skill.LinkType) { $skill = Get-Item -LiteralPath (@($skill.Target)[0]) -Force }
$project = $skill.Parent.Parent.Parent.FullName
$studio = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'AppData/Local/AI-Video-Studio'
$python = Join-Path $studio 'venv/Scripts/python.exe'
$entry = Join-Path $project 'tools/reel_editor.py'
foreach ($file in @($python,$entry,(Join-Path $studio 'memory/studio/studio.sqlite3'),(Join-Path $project 'config/tool-registry.json'))) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing studio file $file. See docs/GUIDE.md." }
}
$env:STUDIO_HOME = $studio
$env:PYTHONUTF8 = '1'
& $python -B $entry @args
exit $LASTEXITCODE
