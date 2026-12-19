"""Offline Phase 2 worker. Run with the project Python 3.11 interpreter."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import psutil

ROOT = Path(os.environ.get("STUDIO_HOME", Path.home() / "AppData/Local/AI-Video-Studio"))
UPSTREAM = ROOT / "OpenMontage"
sys.path.insert(0, str(UPSTREAM))
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", OMP_NUM_THREADS="4")
MODEL = Path.home() / ".cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots/536b0662742c02347bc0e980a01041f333bce120"


def save(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def run(*args, timeout=600, cwd=None):
    result = subprocess.run(list(map(str, args)), capture_output=True, text=True,
                            encoding="utf8", errors="replace", timeout=timeout, cwd=cwd)
    if result.returncode:
        raise RuntimeError(result.stderr[-2500:])
    return result


def probe(path):
    return json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_format",
                          "-of", "json", path).stdout)


@contextmanager
def stage(job, tool, inputs, outputs):
    start = time.perf_counter()
    stop = threading.Event()
    peak = [0]
    proc = psutil.Process()

    def sample():
        while not stop.is_set():
            usage = 0
            for child in [proc, *proc.children(recursive=True)]:
                try:
                    usage += child.memory_info().rss
                except psutil.Error:
                    pass
            peak[0] = max(peak[0], usage)
            stop.wait(0.25)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    event = dict(tool=tool, inputs=inputs, outputs=outputs, health="passed", error=None,
                 timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    try:
        yield event
    except BaseException as error:
        event.update(health="failed", error=str(error))
        raise
    finally:
        stop.set()
        thread.join()
        event.update(seconds=round(time.perf_counter()-start, 3), sampled_peak_tree_mib=round(peak[0]/2**20))
        with (job/"history.jsonl").open("a", encoding="utf8") as file:
            file.write(json.dumps(event, ensure_ascii=False)+"\n")


def analyze(args):
    from tools.analysis.transcriber import Transcriber
    from tools.video.silence_cutter import SilenceCutter
    source = args.source.resolve(strict=True)
    job = args.job.resolve()
    job.mkdir(parents=True, exist_ok=False)
    with stage(job, "ffprobe.inspect", [str(source)], ["source.json"]):
        media = probe(source)
        if not {"audio","video"} <= {s["codec_type"] for s in media["streams"]}:
            raise ValueError("Talking-head input requires both audio and video")
        save(job/"source.json", dict(path=str(source), sha256=digest(source), probe=media))
    # The measured phrase worker peaked below 600 MiB on the audited fixture.
    required_ram = (1536 if args.phrase_boundaries else 2048) * 2**20
    if psutil.virtual_memory().available < required_ram or shutil.disk_usage(job).free < 2*2**30:
        raise RuntimeError("Insufficient headroom for the speech worker")
    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    with tempfile.TemporaryDirectory(dir=job) as temp:
        wav = Path(temp)/"dialogue.wav"
        with stage(job, "ffmpeg.extract", [str(source)], ["temporary 16 kHz mono PCM"]):
            run("ffmpeg","-v","error","-i",source,"-map","0:a:0","-vn","-ac",1,"-ar",16000,wav)
        if args.phrase_boundaries:
            from review_speech import review_phrases
            segments,words=review_phrases(job,args.phrase_boundaries,args.language,wav)
            if not words:
                raise ValueError("Phrase-level ASR returned no words")
            save(job/"transcript.json",dict(segments=segments,word_timestamps=words,
                 language=args.language,device="cpu",compute_type="int8",method="reviewed phrase boundaries"))
            save(job/"words.json",words)
        else:
            with stage(job, "openmontage.transcribe", ["16 kHz mono PCM",str(MODEL)],
                       ["transcript.json","words.json"]) as event:
                if not (MODEL/"model.bin").is_file():
                    raise ValueError("Missing pinned local small model")
                result = Transcriber().execute(dict(input_path=str(wav), output_dir=temp,
                            model_size=str(MODEL), language=args.language))
                if not result.success:
                    raise RuntimeError(result.error)
                save(job/"transcript.json",result.data)
                words=[dict(id=i, uncertain=bool(w["probability"]<0.65), **w)
                       for i,w in enumerate(result.data["word_timestamps"])]
                save(job/"words.json",words)
                event.update(device=result.data["device"], compute_type=result.data["compute_type"], words=len(words))
                if not words:
                    raise ValueError("ASR returned no words")
    with stage(job, "openmontage.silence.mark", [str(source)], ["silence.json"]):
        target=job/"silence.json"
        result=SilenceCutter().execute(dict(input_path=str(source), mode="mark", output_path=str(target)))
        if not result.success:
            raise RuntimeError(result.error)
        if not target.exists():
            save(target,result.data)


def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(required=True)
    analysis=sub.add_parser("analyze")
    analysis.add_argument("source",type=Path)
    analysis.add_argument("job",type=Path)
    analysis.add_argument("--language",default="hi")
    analysis.add_argument("--phrase-boundaries",nargs="+",type=float,
                          help="Decode reviewed phrase spans independently using cached CPU int8 ASR")
    analysis.set_defaults(function=analyze)
    rendering=sub.add_parser("render")
    rendering.add_argument("job",type=Path)
    rendering.add_argument("plan",type=Path)
    rendering.add_argument("--fps",type=int,choices=[24,25,30,50,60],default=30)
    rendering.add_argument("--script",choices=["devanagari","roman"],default="devanagari")
    def dispatch_render(args):
        from studio_render import render
        render(args)
    rendering.set_defaults(function=dispatch_render)
    args=parser.parse_args()
    args.function(args)


if __name__=="__main__":
    main()





