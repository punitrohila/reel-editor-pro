$ErrorActionPreference = 'Stop'
$canonical = Get-Item -LiteralPath (Join-Path $PSScriptRoot '../.agents/skills/reel-editor-pro')
if (!(Test-Path -LiteralPath (Join-Path $canonical.FullName 'SKILL.md'))) { throw 'Missing canonical skill' }
$homeDir = [Environment]::GetFolderPath('UserProfile')

# 1. Codex global personal skill junction (~/.agents/skills/reel-editor-pro)
$codexParent = Join-Path $homeDir '.agents/skills'
New-Item -ItemType Directory -Force -Path $codexParent | Out-Null
$codexLink = Join-Path $codexParent 'reel-editor-pro'
$oldCodex = Get-Item -LiteralPath $codexLink -Force -ErrorAction SilentlyContinue
if ($oldCodex) {
    if ($oldCodex.LinkType -ne 'Junction') { throw "Existing unmanaged skill at $codexLink" }
    if (@($oldCodex.Target)[0] -ne $canonical.FullName) {
        [System.IO.Directory]::Delete($codexLink)
        New-Item -ItemType Junction -Path $codexLink -Target $canonical.FullName | Select-Object FullName, Target
    } else {
        $oldCodex | Select-Object FullName, Target
    }
} else {
    New-Item -ItemType Junction -Path $codexLink -Target $canonical.FullName | Select-Object FullName, Target
}

# 2. Antigravity global skill entry (~/.gemini/config/skills/reel-editor-pro)
# Antigravity ignores top-level directory junctions when scanning skills, so use a real directory
# with a hardlinked SKILL.md and directory junctions for references and scripts.
$agyParent = Join-Path $homeDir '.gemini/config/skills'
New-Item -ItemType Directory -Force -Path $agyParent | Out-Null
$agyDir = Join-Path $agyParent 'reel-editor-pro'
$oldAgy = Get-Item -LiteralPath $agyDir -Force -ErrorAction SilentlyContinue
if ($oldAgy -and $oldAgy.LinkType) {
    if ($oldAgy.LinkType -ne 'Junction') { throw "Existing unmanaged link at $agyDir" }
    [System.IO.Directory]::Delete($agyDir)
}
New-Item -ItemType Directory -Force -Path $agyDir | Out-Null

$srcSkill = Join-Path $canonical.FullName 'SKILL.md'
$dstSkill = Join-Path $agyDir 'SKILL.md'
$dstInfo = Get-Item -LiteralPath $dstSkill -Force -ErrorAction SilentlyContinue
if ($dstInfo) {
    if ($dstInfo.LinkType -and $dstInfo.LinkType -ne 'HardLink') {
        $dstInfo.Delete()
    } else {
        $srcHash = (Get-FileHash -LiteralPath $srcSkill -Algorithm SHA256).Hash
        $dstHash = (Get-FileHash -LiteralPath $dstSkill -Algorithm SHA256).Hash
        if ($srcHash -ne $dstHash -or $dstInfo.LinkType -ne 'HardLink') {
            [System.IO.File]::Delete($dstSkill)
        }
    }
}
if (!(Test-Path -LiteralPath $dstSkill -PathType Leaf)) {
    try {
        New-Item -ItemType HardLink -Path $dstSkill -Target $srcSkill | Out-Null
    } catch {
        Copy-Item -LiteralPath $srcSkill -Destination $dstSkill -Force
    }
}

foreach ($sub in @('references', 'scripts')) {
    $subTarget = Join-Path $canonical.FullName $sub
    $subLink = Join-Path $agyDir $sub
    $oldSub = Get-Item -LiteralPath $subLink -Force -ErrorAction SilentlyContinue
    if ($oldSub) {
        if ($oldSub.LinkType -ne 'Junction') { throw "Existing unmanaged directory at $subLink" }
        if (@($oldSub.Target)[0] -ne $subTarget) {
            [System.IO.Directory]::Delete($subLink)
            New-Item -ItemType Junction -Path $subLink -Target $subTarget | Out-Null
        }
    } else {
        New-Item -ItemType Junction -Path $subLink -Target $subTarget | Out-Null
    }
}
Get-Item -LiteralPath $agyDir -Force | Select-Object FullName, LinkType
