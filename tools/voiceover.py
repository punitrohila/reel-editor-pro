"""Voiceover bridge reusing OpenMontage TTS adapters (defaulting to Gemini Charon)."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from route_engine import digest, probe
from studio import UPSTREAM

USER_OPENMONTAGE = Path.home() / "OpenMontage"
USER_VENV_PY = USER_OPENMONTAGE / ".venv/Scripts/python.exe"
PLACEHOLDER_PREFIXES = ("your_", "sk-...", "AIza...", "...")


def _is_real_secret(value: str) -> bool:
    v = value.strip().strip('"').strip("'")
    return bool(v) and not any(v.startswith(p) for p in PLACEHOLDER_PREFIXES) and v.lower() != "false"


def load_openmontage_env(env: dict[str, str] | None = None) -> tuple[dict[str, str], dict[str, bool]]:
    """Populate missing Google/Gemini credential keys from ~/OpenMontage/.env without exposing values."""
    target = dict(os.environ if env is None else env)
    dotenv = USER_OPENMONTAGE / ".env"
    keys = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION")
    if dotenv.is_file():
        for raw in dotenv.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k in keys and k not in target and _is_real_secret(v):
                target[k] = v
    creds = {
        "GEMINI_API_KEY": bool(target.get("GEMINI_API_KEY")),
        "GOOGLE_API_KEY": bool(target.get("GOOGLE_API_KEY")),
        "GOOGLE_APPLICATION_CREDENTIALS": bool(target.get("GOOGLE_APPLICATION_CREDENTIALS") and Path(target["GOOGLE_APPLICATION_CREDENTIALS"]).is_file()),
    }
    return target, creds


def _openmontage_root() -> Path:
    return USER_OPENMONTAGE if (USER_OPENMONTAGE / "tools/audio/gemini_tts.py").is_file() else UPSTREAM


def _tts_python() -> Path:
    return USER_VENV_PY if USER_VENV_PY.is_file() else Path(sys.executable)


def _run_openmontage_tts(payload: dict, env: dict[str, str]) -> dict:
    root = _openmontage_root()
    py = _tts_python()
    code = (
        "import json, sys; "
        f"sys.path.insert(0, {str(root)!r}); "
        "from tools.audio.gemini_tts import GeminiTTS; "
        "import tools.audio.gemini_tts as gt, tools.google_credentials as gc; "
        "orig_client = gc.get_genai_client; "
        "gc.get_genai_client = lambda http_options=None, **kw: orig_client(http_options=http_options or {'api_version': 'v1beta'}, **kw); "
        "inp = json.loads(sys.stdin.read()); "
        "dry = inp.pop('_dry_run', False); "
        "t = GeminiTTS(); "
        "req = t.build_request(inp); "
        "out = {'status': str(t.get_status().value), 'request': req} if dry else (lambda r: {'success': r.success, 'data': r.data, 'error': r.error})(t.execute(inp)); "
        "print(json.dumps(out, ensure_ascii=True))"
    )
    proc = subprocess.run(
        [str(py), "-I", "-B", "-c", code],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=180,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    return json.loads(proc.stdout)


def status_report() -> dict:
    env, creds = load_openmontage_env()
    root = _openmontage_root()
    py = _tts_python()
    has_google = any(creds.values())
    return {
        "openmontage_root": str(root),
        "user_openmontage_present": USER_OPENMONTAGE.is_dir(),
        "dotenv_present": (USER_OPENMONTAGE / ".env").is_file(),
        "tts_python": str(py),
        "credentials_configured": creds,
        "default_voice": "Charon",
        "default_model": "gemini-3.8-flash-tts",
        "gemini_tts_status": "available" if has_google else "unavailable",
        "google_tts_status": "available" if has_google else "unavailable",
        "piper_installed": bool(shutil.which("piper")),
    }


def mix_voiceover(video: Path, audio: Path, out: Path, bed_volume: float, replace_audio: bool) -> dict:
    v_path = video.resolve(strict=True)
    a_path = audio.resolve(strict=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    v_probe = probe(v_path)
    has_video_audio = any(s.get("codec_type") == "audio" for s in v_probe.get("streams", []))
    tmp = out.with_name(out.stem + ".partial" + out.suffix)
    if replace_audio or not has_video_audio:
        filter_str = "[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:LRA=11:TP=-1.5[outa]"
    else:
        filter_str = (
            f"[0:a]aresample=48000,volume={bed_volume}[bed];"
            "[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:LRA=11:TP=-1.5[vo];"
            "[bed][vo]amix=inputs=2:duration=first:dropout_transition=2[outa]"
        )
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(v_path), "-i", str(a_path),
        "-filter_complex", filter_str, "-map", "0:v:0", "-map", "[outa]",
        "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(tmp),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    return {"output": str(out.resolve()), "sha256": digest(out), "probe": probe(out)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="reel.ps1 voiceover")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="Inspect OpenMontage voiceover readiness and credential presence")

    gen = sub.add_parser("generate", help="Generate WAV voiceover via OpenMontage GeminiTTS (default Charon)")
    gen.add_argument("--text", help="Plain narration text")
    gen.add_argument("--text-file", type=Path, help="UTF-8 file containing narration text")
    gen.add_argument("--voice", default="Charon", help="Gemini TTS voice_id (default: Charon)")
    gen.add_argument("--model", default="gemini-3.8-flash-tts", choices=["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"])
    gen.add_argument("--style", default="Deep documentary narration, calm, clear, authoritative")
    gen.add_argument("--out", type=Path, required=True, help="Output .wav path")
    gen.add_argument("--dry-run", action="store_true", help="Validate request offline without network call")
    gen.add_argument("--approve-paid", action="store_true", help="Explicitly authorize paid Gemini API call")

    mix = sub.add_parser("mix", help="Mix an authorized voiceover track onto a rendered video")
    mix.add_argument("--video", type=Path, required=True)
    mix.add_argument("--audio", type=Path, required=True)
    mix.add_argument("--out", type=Path, required=True)
    mix.add_argument("--bed-volume", type=float, default=0.15)
    mix.add_argument("--replace-audio", action="store_true")

    args = parser.parse_args(argv)
    if args.action == "status":
        print(json.dumps(status_report(), indent=2, ensure_ascii=True))
        return 0
    if args.action == "mix":
        print(json.dumps(mix_voiceover(args.video, args.audio, args.out, args.bed_volume, args.replace_audio), indent=2, ensure_ascii=True))
        return 0

    text = args.text
    if args.text_file:
        text = args.text_file.read_text(encoding="utf-8-sig").strip()
    if not text:
        parser.error("Provide --text or --text-file")
    env, creds = load_openmontage_env()
    payload = {
        "text": text,
        "voice_id": args.voice,
        "model_id": args.model,
        "style": args.style,
        "output_path": str(args.out.resolve()),
        "_dry_run": bool(args.dry_run),
    }
    if args.dry_run:
        res = _run_openmontage_tts(payload, env)
        res["credentials_configured"] = creds
        print(json.dumps(res, indent=2, ensure_ascii=True))
        return 0
    if not any(creds.values()):
        print(json.dumps({"success": False, "error": "Missing GEMINI_API_KEY, GOOGLE_API_KEY, or GOOGLE_APPLICATION_CREDENTIALS in environment or ~/OpenMontage/.env", "credentials_configured": creds}, indent=2))
        return 1
    if not args.approve_paid:
        print(json.dumps({"success": False, "error": "Explicit approval required: re-run with --approve-paid to authorize Gemini TTS API usage"}, indent=2))
        return 1
    res = _run_openmontage_tts(payload, env)
    if not res.get("success"):
        print(json.dumps(res, indent=2, ensure_ascii=True))
        return 1
    res["sha256"] = digest(Path(res["data"]["output"]))
    print(json.dumps(res, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
