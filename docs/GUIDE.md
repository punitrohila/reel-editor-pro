# Windows setup and recovery

Use a stable local checkout with room for a separate private studio. The code uses Windows file locks and executable paths. Keep source media, SQLite databases and project deliverables outside Git.

## Base installation

1. Check Git, the Python 3.11 launcher, FFmpeg and FFprobe on PATH. FFmpeg needs libass and libx264. Confirm Nirmala UI is available for Hindi. Review tools/setup-windows.ps1 and docs/phase2-requirements.lock before running them. The script downloads pinned OpenMontage source and Python packages, including a faster-whisper Git dependency. It skips models, drivers and paid APIs.
2. Run the commands below from a trusted checkout in PowerShell. Stop if your machine disallows scripts and use the reviewed individual commands in the script under your local policy.
3. Install the user link only after checking the health report. Keep this checkout in place.

~~~powershell
.\tools\setup-windows.ps1
.\tools\install-personal.ps1
$reel = "$HOME\.agents\skills\reel-editor-pro\scripts\reel.ps1"
& $reel doctor
& $reel memory status
& $reel improve status
~~~

The launcher resolves the user link back to this checkout. In a new Codex chat outside the repository, select $reel-editor-pro and ask it to check the studio. Compare the database path with the one above. A healthy database alone does not establish speech or graphics readiness.

### Offline transcription

Review the [faster-whisper small model](https://huggingface.co/Systran/faster-whisper-small) and storage requirements before downloading. The default snapshot is pinned in tools/studio.py. If you approve the download, run this once in PowerShell using the studio environment.

~~~powershell
$python = "$HOME\AppData\Local\AI-Video-Studio\venv\Scripts\python.exe"
& $python -c "from huggingface_hub import snapshot_download; print(snapshot_download('Systran/faster-whisper-small', revision='536b0662742c02347bc0e980a01041f333bce120'))"
& $reel doctor
~~~

Check the returned path against MODEL in tools/studio.py, especially with a custom cache. Verify transcription on an authorized sample before relying on it. Keep original and reviewed words separate.

### Optional operations

The registry describes the development setup. Check actual eligibility locally. A missing engine should leave a speaker-only path available.

- For authored browser graphics, inspect tools/route_engine.py for the pinned Node and Chrome locations. Under the private root, use motion/runtime for dependencies. Reconstruct package.json dependencies from the root package in docs/phase3-package-lock.json and use npm ci after reviewing packages. Audit use rights and test a decoded preview. Commercial Remotion routing is disabled by default.
- For knowledge search use the upstream names and pins in versions.lock and tools/route_policy.py under motion/upstream. An absent template catalog yields an empty shortlist. Opus templates also require reviewed source, a catalog and compatible core files. No third-party template library is bundled.
- For CPU Blender, Manim and face analysis inspect tools/advanced_visual.py, docs/phase7-runtime.lock and config/phase7-identities.json. The advanced Python environment is separate. Verify identity and test outputs before enabling an operation. Never replace reference hashes solely to force a pass.
- Voiceover is an optional external bridge with separate dependencies. Keep it off unless the user authorizes provider access, data transfer and cost. Generative video remains a separate development task.

## First edit

Open a new chat, supply an authorized path and ask for a full edit with reviewed captions. The directing agent reads scoped memory, prepares words, drafts the plan and checks it before rendering. Use the [workflow reference](../.agents/skills/reel-editor-pro/references/workflows.md) for command details. The unattended auto path preserves the source without semantic judgement. Confirm the preview before delivery.

The private root is %USERPROFILE%\AppData\Local\AI-Video-Studio. Look in routing/jobs for editable revisions and production/deliveries for finished variants. Replace example revision placeholders in config/phase8-review.json before running a queue. Retain the receipt when requesting changes.

## Recovery and tests

- Existing studio or partial setup? The installer stops. Inspect the directory and back up both closed databases and jobs. Resume only missing steps after checking the current interpreter, pin and dependencies. The init script creates a fresh pair of stores only when both are absent. Never reset an existing profile.
- Use memory backup with a fresh label before any restore. Rehearse restoration in isolation. Keep synthetic feedback in test namespaces and require separate approval for improvement development and promotion.
- For a broken link inspect the junction target before changing it. The installer will not replace another checkout. Roll back by restoring the prior link and known-good environment. Keep source files and accepted outputs.
- For failed renders inspect routes.json and events.jsonl, repair the failed dependency and retry the same manifest. Leave optional engines disabled when qualification fails.
- Run the following with the environment from the demo or the studio. The six tests cover delivery logic including timing, isolation and input validation. They do not provision a host.

~~~powershell
& $python -B -m unittest discover -s tools -p "test_*.py"
~~~

## AI host setup

**Google Antigravity and OpenAI Codex.** The Windows personal installer creates both entries. Open the repository from the intended host after provisioning the local runtime. Ask the agent to read AGENTS.md and the canonical .agents/skills/reel-editor-pro/SKILL.md, then verify doctor and memory status from an unrelated directory. Confirm both resolve the same private studio. Antigravity discovery and a complete known-source editing run were verified on the development machine.

**Claude Code (planned).** Open the repository in Claude Code and ask it to inspect AGENTS.md and the canonical skill. Verify its supported skill installation mechanism and launcher resolution before registering a personal skill. Run doctor and a synthetic editing test. The Claude Code host itself has not yet been qualified.
