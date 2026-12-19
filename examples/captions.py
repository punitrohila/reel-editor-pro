"""Generate a short caption fixture with the studio's real ASS authoring path."""
import sys
import subprocess
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from studio_render import captions
from production import subtitles
import json

def render(target):
    if target.exists():
        raise FileExistsError(target)
    phrases = ["One small idea", "becomes a story", "one cut at a time"]
    words, cues = [], []
    for index, phrase in enumerate(phrases):
        first = len(words)
        count = len(phrase.split())
        for j in range(count):
            words.append(dict(id=len(words), cut=0, output=[2*index+2*j/count, 2*index+2*(j+1)/count]))
        cues.append(dict(words=[first,len(words)-1], roman=phrase, devanagari=phrase))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        captions(work, dict(captions=cues), dict(word_map=words))
        rows=json.loads((work/"caption-map.json").read_text(encoding="utf-8-sig"))
        exact=subtitles(work, work, rows, dict(word_map=words), "roman",
                        [0,0,"words",0,0,88], "#CAFF66", 8, "Arial")
        if exact != len(cues):
            raise ValueError("Expected word-level timing")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-n","-f","lavfi","-i",
            "color=c=0x13182D:s=540x960:r=30:d=6","-vf","ass=roman.ass",
            "-c:v","libx264","-pix_fmt","yuv420p",str(target.resolve())],cwd=tmp,check=True)

if __name__=="__main__":
    render(Path("captions.mp4"))
