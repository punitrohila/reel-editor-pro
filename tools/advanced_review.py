"""Local timeline review, dialogue analysis and sound-design benchmarks."""
import argparse
import html
import json
import math
import re
import wave
from pathlib import Path

import numpy as np
from route_engine import HOME, PROJECT, ROOT, digest, execute, probe, read, save

POLICY = read(PROJECT / "config/routing-policy.json")

def media(directory, name, args):
    return execute(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], directory,
                   directory / (name + ".log"), POLICY)

def review(folder, a, b, revision=False):
    timeline = read(folder / "timeline.json")
    if not 0 <= a < b <= timeline["duration"] or round(b*30) <= round(a*30):
        raise ValueError("Range outside timeline or shorter than one frame")
    src = folder / "final.mp4"
    if digest(src) != read(folder / "final-receipt.json")["sha256"]:
        raise ValueError("Final asset hash mismatch")
    dest = folder / ("review-edited" if revision else "review")
    dest.mkdir(exist_ok=True)
    (dest/"film.html").write_text(
        '<meta name="viewport" content="width=1080, height=1920"><section>'
        f'<video src="../final.mp4#t={a},{b}" at="0" style="width:1080px;height:1920px"></video></section>',
        encoding="utf8")
    rows = "".join(f'<li>{s["start"]:.2f}Ã¢â‚¬â€œ{s["end"]:.2f} s Ã‚Â· {html.escape(s["topic"])}</li>'
                   for s in read(folder/"direction.json")["scenes"])
    (dest/"timeline.html").write_text('<meta charset=utf-8><title>Timeline review</title>'
        '<video controls width=320 src="../preview.mp4"></video><ol>'+rows+
        f'</ol><label>Start (seconds) <input id="start" type="number" step="0.033333" value="{a:g}"></label> '
        f'<label>End <input id="end" type="number" step="0.033333" value="{b:g}"></label> '
        '<button id="play">Preview range</button> <button id="download">Save export request</button> <output id="request"></output>'
        """<script>
const v=document.querySelector("video"),a=document.querySelector("#start"),b=document.querySelector("#end");
const request=document.querySelector("#request");
function valid(){return Number.isFinite(v.duration)&&a.valueAsNumber>=0&&b.valueAsNumber<=v.duration&&Math.round(b.valueAsNumber*30)>Math.round(a.valueAsNumber*30);}
function show(){request.textContent=valid()?JSON.stringify({range:[a.valueAsNumber,b.valueAsNumber]}):"Choose a valid range";}
a.oninput=b.oninput=v.onloadedmetadata=show;
document.querySelector("#play").onclick=()=>{show();if(valid()){v.currentTime=a.valueAsNumber;v.play();}};
document.querySelector("#download").onclick=()=>{
  if(!valid())return;
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([JSON.stringify({range:[a.valueAsNumber,b.valueAsNumber]})],{type:"application/json"}));
  link.download="range.json";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
v.ontimeupdate=()=>{if(!v.paused&&v.currentTime>=b.valueAsNumber)v.pause();};
</script>""", encoding="utf8")
    output = dest/"selection.mp4"
    m = media(dest,"export",["-ss",str(a),"-i",src,"-t",str(b-a),"-c:v","libx264","-threads","2","-c:a","aac",output])
    actual = float(probe(output)["format"]["duration"])
    if abs(actual-(b-a)) > .05: raise ValueError("Range duration mismatch")
    save(dest/"export.json",dict(request=dict(range=[a,b]),source_sha256=digest(src),
         timeline_sha256=digest(folder/"timeline.json"),result_sha256=digest(output),duration=actual,metrics=m))

def speech(job):
    words = read(job/"review-words.json")
    tokens = [re.sub(r"[^\w\u0900-\u097f]+","",w["word"].strip().casefold()) for w in words]
    seen, repeats, gaps = {}, [], []
    for i in range(len(tokens)):
        if i and words[i]["start"]-words[i-1]["end"] >= .40:
            gaps.append([words[i-1]["end"],words[i]["start"]])
        gram = tuple(tokens[i:i+3])
        if len(gram)==3 and all(gram):
            if gram in seen and i-seen[gram]>=3: repeats.append([seen[gram], i, list(gram)])
            seen[gram]=i
    return dict(repeated_triples=repeats, gap_candidates=gaps,
                uncertain_ids=[w["id"] for w in words if w.get("uncertain")],
                automatic_cuts=[], transcript_sha256=digest(job/"review-words.json"))

def sound(folder):
    """Export a dialogue-only cleanup example from the passed edit."""
    dest=folder/"dialogue-review"
    dest.mkdir(exist_ok=True)
    return media(dest,"cleanup",["-i",folder/"final.mp4","-t","6","-af",
                 "afftdn=nf=-45,loudnorm=I=-16:LRA=11:TP=-1.5","-ar","48000","-vn",dest/"dialogue.wav"])

def main(argv):
    cli=argparse.ArgumentParser()
    sub=cli.add_subparsers(dest="op",required=True)
    for op in ("review","export-request","sound","speech","brief"):
        p=sub.add_parser(op)
        if op=="brief":
            p.add_argument("description")
            p.add_argument("--fallback",choices=["original","linked-rings"],default="original")
        elif op=="speech":p.add_argument("job",type=Path)
        else:
            p.add_argument("revision")
            if op=="export-request":p.add_argument("request",type=Path)
            if op=="review":p.add_argument("start",type=float);p.add_argument("end",type=float)
    args=cli.parse_args(argv)
    if args.op=="speech": print(json.dumps(speech(args.job),ensure_ascii=True));return
    if args.op=="brief":
        if not 1<=len(args.description.strip())<=500:cli.error("Expected 1 to 500 characters")
        from visual_brief import resolve
        print(json.dumps(resolve(dict(description=args.description,fallback=args.fallback))))
        return
    from route_policy import health,registry
    engine=POLICY["review_operations"].get(args.op)
    if engine!="ffmpeg" or health(registry()[engine])!="ready":cli.error("Local FFmpeg operation unavailable")
    if not re.fullmatch("[a-f0-9]{24}",args.revision):cli.error("Invalid studio revision")
    folder=HOME/"jobs"/args.revision
    if read(folder/"state.json")["status"]!="passed":cli.error("Revision must pass quality checks")
    if args.op=="export-request":
        request=read(args.request)
        interval=request.get("range") if isinstance(request,dict) else None
        if (not isinstance(request,dict) or set(request)!={"range"} or not isinstance(interval,list) or len(interval)!=2
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in interval)):
            cli.error("Expected a single numeric export range")
        review(folder,*interval,revision=True)
    elif args.op=="review":review(folder,args.start,args.end)
    else:sound(folder)

