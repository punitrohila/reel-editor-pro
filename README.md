![Reel Editor Pro. Direct the edit in plain language. Keep the footage on your PC.](assets/cover.svg)

# Reel Editor Pro

**A local-first AI video editing skill for Google Antigravity and OpenAI Codex on Windows. Claude Code is a planned compatibility target.** Turn a talking-head recording into a portrait reel with editable captions, a review preview and a record of every cut.

[Architecture](#architecture) · [AI hosts](#ai-host-compatibility) · [Get started](#get-started) · [Run the demo](#try-the-caption-engine) · [Setup guide](docs/GUIDE.md) · [Roadmap](docs/ROADMAP.md) · [Report a bug](https://github.com/punitrohila/reel-editor-pro/issues/new)

> “Keep the whole explanation. Add Hindi captions, show the relationship with a diagram, and leave my face visible during the last line.”

Your AI agent reads the brief and directs the edit. Local tools transcribe, render and check the result. Ask for a change by timestamp and keep the previous version.

## Try the caption engine

<p align="center"><img src="assets/captions.gif" width="540" alt="A six-second example of word timing with the active phrase turning lime"></p>

This loop is cropped from an actual synthetic render. It uses the same ASS subtitle writer and word timing as delivery. No account, footage or speech model is needed for this example.

On Windows with Python 3.11 and FFmpeg with libass and libx264 on PATH, run the following from the repository root.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy psutil jsonschema
.\.venv\Scripts\python.exe examples\captions.py
~~~

Open the resulting `captions.mp4`. The demo refuses to overwrite it.

## Get started

~~~powershell
git clone https://github.com/punitrohila/reel-editor-pro.git
cd reel-editor-pro
~~~

Open the folder in Antigravity or Codex and paste this request. For Claude Code, follow the compatibility notes below and verify the skill before use.

> Read AGENTS.md and docs/GUIDE.md. Inspect this Windows PC, preserve any existing installation, set up the local editing skill and verify it from a different folder. Ask before large downloads, paid APIs or uploads. Show which operations actually passed.

Prefer doing it yourself? Follow the [Windows setup guide](docs/GUIDE.md). The base installer is for a fresh machine. The full edit path also requires the offline speech model. Optional motion engines need separate setup.


## Architecture

One master skill coordinates creative direction, specialist skill discovery, deterministic rendering, memory, quality checks and controlled upgrades.

```mermaid
flowchart TD
    U["Natural-language editing request"] --> H["Antigravity / Codex / Claude Code (planned)"]
    H --> M["Reel Editor Pro master skill"]
    M <--> D["Creative direction and scene planning"]
    M <--> P["Scoped persistent memory"]
    M --> S["Specialist skill & template discovery"]
    D --> R["Intelligent tool router"]
    S --> R
    R --> E["Picture editing: OpenMontage"]
    R --> G["Graphics: HyperFrames / Remotion / Blender / Manim"]
    R --> C["Speech & captions: faster-whisper / libass"]
    R --> F["Face analysis: OpenCV / YuNet"]
    E --> X["Composition & audio: FFmpeg"]
    G --> X
    C --> X
    F --> X
    X --> Q["Preview, quality checks & job monitoring"]
    Q --> O["Video export + editable project"]
    Q --> L["Execution history & scoped feedback"]
    L --> P
    L --> I["Improvement proposal → isolated tests → approval"]
    I -->|"Approved changes or rollback"| R
```

The router checks operation eligibility and records decisions and fallbacks. Monitoring covers job execution, tool health and quality checks. Improvements require explicit approval after testing.

## AI host compatibility

| Host | Windows beta status |
| --- | --- |
| Google Antigravity | Global discovery, startup checks and a known-source editing run verified on the development PC. |
| OpenAI Codex | Personal skill discovery, startup and known-source editing verified on the development PC. |
| Claude Code | Portable skill format and planned compatibility target. Host installation and end-to-end execution still require testing. |

All hosts share the same local editing engines and private studio stores when configured correctly. See [host setup](docs/GUIDE.md#ai-host-setup). The project is independent of the host vendors.

## What you can ask for

| Your brief | What the studio does |
| --- | --- |
| “पूरा वीडियो रखो और हिंदी कैप्शन लगाओ।” | Keep the full take and review Devanagari or Roman captions against speech. |
| “Cut a short highlight from the strongest point.” | Map chosen intervals back to the source and record why they were retained. |
| “Use our brand colours only for this client.” | Retrieve scoped preferences and isolate delivery variants by brand. |
| “Change the caption at 12 seconds.” | Reuse a passed picture edit when only finishing changes. |
| “Explain why you chose that graphic.” | Inspect eligible engines, the selected operation and fallback history. |

## What happens to a clip

1. **Prepare** · Inspect the source and transcribe locally with faster-whisper.
2. **Direct** · Review the transcript, choose cuts and author a scene plan. Full content is the default.
3. **Render** · Use OpenMontage for picture editing and FFmpeg for finishing. Optional adapters handle selected graphics.
4. **Review** · Check captions, sync, loudness and frames. Deliver a preview, final export and editable plan.

The default target is 1080 × 1920 at 30 fps. The studio keeps project data outside this checkout. See [privacy and reporting](SECURITY.md) before sharing logs.

## Beta status

The original Windows setup was exercised with one Hindi talking-head clip and synthetic fixtures. The public source includes six delivery tests. A clean-machine installation, unfamiliar speakers, mixed-language accuracy and creative quality still need independent review. The included demo tests caption rendering only.

No generative video model, private memory, model weights, stock footage or API credentials are bundled. Check third-party terms before commercial use. See [the roadmap](docs/ROADMAP.md) for current boundaries.
