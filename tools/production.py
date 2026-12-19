"""Render and verify delivery variants of an approved studio timeline."""
import argparse
import subprocess
import json
import math
import re
import shutil
import time
import wave
from pathlib import Path

import numpy as np
from advanced_review import media
from route_engine import HOME, ROOT, PROJECT, digest, fingerprint, probe, read, save, slot
from studio_qc import inspect

BASE=ROOT/"production"
POLICY=read(PROJECT/"config/routing-policy.json")

def token(text):
    if not isinstance(text,str) or not re.fullmatch("[a-zA-Z0-9_-]{1,64}",text):
        raise ValueError("Invalid identifier")
    return text

def revision(value):
    if not re.fullmatch("[0-9a-f]{24}",value):raise ValueError("Invalid revision")
    folder=HOME/"jobs"/value
    if read(folder/"state.json")["status"]!="passed":raise ValueError("Revision has not passed QC")
    return folder

def palette(value):
    if not re.fullmatch("#[a-fA-F0-9]{6}",value):raise ValueError("Invalid RGB")
    return "&H00"+value[5:7]+value[3:5]+value[1:3]

def stamp(seconds):
    cs=round(seconds*100)
    return f"{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}"

def subtitles(folder,work,cues,timeline,script,profile,color,margin,font):
    source=(folder/(script+".ass")).read_text(encoding="utf-8-sig")
    head=source.split("Dialogue:",1)[0].splitlines()
    for i,line in enumerate(head):
        if line.startswith("Style: Studio,"):
            fields=line.split(",");fields[1]=font;fields[2]=str(profile[5]);fields[3]=palette(color)
            fields[4]="&H00FFFFFF";fields[-4]=str(max(110,round(1080*margin/100)))
            fields[-3]=str(max(145,round(1080*margin/100)));head[i]=",".join(fields)
    timings={w["id"]:w["output"] for w in timeline["word_map"]}
    exact=0
    for c in cues:
        words=c[script].split()
        if any(x in c[script] for x in "{}\\\r\n") or not words or any(any(x in w for x in "{}\\\r\n") for w in words):
            raise ValueError("Caption text must contain plain words")
        body=" ".join(words)
        ids=list(range(c["words"][0],c["words"][1]+1))
        if profile[2]=="words" and len(ids)==len(words) and all(k in timings for k in ids):
            times=[max(c["start"],min(c["end"],timings[k][0])) for k in ids]+[c["end"]]
            times[0]=c["start"]
            if times==sorted(times):
                body=" ".join("{\\k"+str(max(0,round(times[j+1]*100)-round(times[j]*100)))+"}"+word for j,word in enumerate(words))
                exact+=1
        head.append(f'Dialogue: 0,{stamp(c["start"])},{stamp(c["end"])},Studio,,0,0,0,,{body}')
    (work/(script+".ass")).write_text("\n".join(head)+"\n",encoding="utf8")
    save(work/"caption-map.json",cues)
    return exact

def effects(path,duration,starts):
    """Short air swishes at graphic entrances."""
    rate=48000
    rng=np.random.default_rng(8)
    with wave.open(str(path),"wb") as out:
        out.setparams((1,2,rate,0,"NONE",""))
        for first in range(0,round(duration*rate),rate):
            t=np.arange(first,min(first+rate,round(duration*rate)))/rate
            envelope=np.zeros(len(t))
            for start in starts:
                x=np.clip((t-start)/.16,0,1)
                envelope+=4*x*(1-x)
            samples=np.convolve(rng.standard_normal(len(t)),np.ones(6)/6,mode="same")[:len(t)]
            out.writeframes((np.clip(samples*envelope*.035,-1,1)*32767).astype("<i2").tobytes())

def audio(folder,work,timeline,original,mode,starts):
    d=timeline["duration"]; metrics={}
    filters=[];groups=[]
    for i,cut in enumerate(timeline["retained"]):
        a,b=cut["source"];filters.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]");groups.append(f"[a{i}]")
    filters.append("".join(groups)+f"concat=n={len(groups)}:a=1:v=0,afftdn=nf=-45[d]")
    metrics["dialogue"]=media(work,"dialogue",["-i",original,"-filter_complex",";".join(filters),"-map","[d]","-ar","48000","-c:a","pcm_s16le",work/"dialogue.wav"])
    args=["-i",work/"dialogue.wav"]
    chain="[0:a]anull[out]"
    if mode=="cue" and starts:
        effects(work/"effects.wav",d,starts);args+=["-i",work/"effects.wav"]
        chain="[0:a][1:a]amix=inputs=2:normalize=0[out]"
    chain+=";[out]loudnorm=I=-16:LRA=11:TP=-1.5[mix]"
    metrics["mix"]=media(work,"mix",[*args,"-filter_complex",chain,"-map","[mix]","-ar","48000","-c:a","pcm_s16le",work/"mix.wav"])
    return metrics

def finish(spec):
    from production_brand import resolve
    if not isinstance(spec,dict):raise ValueError("Invalid job")
    folder=revision(spec["revision"])
    scope_file=folder/"memory-context.json"
    scope=read(scope_file)["scope"] if scope_file.exists() else dict(brand="",project=read(folder/"direction.json")["source_sha256"])
    if scope["brand"] and scope["brand"]!=spec.get("brand",""):
        raise ValueError("Source revision belongs to a different brand")
    if spec.get("project",scope["project"])!=scope["project"]:
        raise ValueError("Revision and project scope differ")
    spec,memory=resolve(dict(spec,project=scope["project"]))
    allowed={"revision","style","platform","brand","accent","script","corrections","export","reference","name","brand_assets","font"}
    if not isinstance(spec,dict) or set(spec)-allowed:raise ValueError("Unknown finishing option")
    style=spec["style"];platform=spec["platform"]
    profile=list(read(PROJECT/"config/production-styles.json")[style])
    export=dict(read(PROJECT/"config/platform-exports.json")[platform])
    overrides=spec.get("export",{})
    if not isinstance(overrides,dict) or not isinstance(spec.get("brand_assets",{}),dict) or not isinstance(spec.get("corrections",{}),dict):
        raise ValueError("Invalid configuration object")
    if set(overrides)-set(export):raise ValueError("Unknown export setting")
    export.update(overrides)
    w,h,fps=[export[k] for k in ("width","height","fps")]
    if (w,h) not in [(1080,1920),(720,1280),(360,640)] or fps not in (24,25,30) or (export["video"],export["audio"])!=("libx264","aac"):raise ValueError("Unqualified delivery format")
    if not 256<=export["kbps"]<=16000 or not 64<=export["audio_kbps"]<=320 or not 5<=export["safe_margin_pct"]<=20:raise ValueError("Unsupported bitrate or margins")
    source=Path(read(folder/"asset_manifest.json")["assets"][0]["path"])
    plan=read(folder/"direction.json");timeline=read(folder/"timeline.json");dur=timeline["duration"]
    if not 0<dur<=export["max_seconds"]:raise ValueError("Timeline exceeds profile duration")
    if digest(source)!=plan["source_sha256"]:raise ValueError("Original hash mismatch")
    picture=folder/"picture.mp4"
    if digest(picture)!=read(folder/"picture-receipt.json")["sha256"]:raise ValueError("Picture hash mismatch")
    cues=read(folder/"caption-map.json");script=spec.get("script",plan["script"])
    if script not in ("devanagari","roman"):raise ValueError("Invalid caption script")
    for k,v in spec.get("corrections",{}).items():
        i=int(k)
        if i<0 or i>=len(cues) or not isinstance(v,str) or not 1<=len(v)<=240:raise ValueError("Invalid correction")
        cues[i][script]=v
    accent=spec.get("accent","#FFDC90");palette(accent)
    if "reference" in spec:
        ref=read(Path(spec["reference"]));rgb=ref["measured"]["mean_rgb"]
        if len(rgb)!=3 or any(type(x)!=int or not 0<=x<=255 for x in rgb):raise ValueError("Invalid reference palette")
        # Bias caption accent toward a legible tint from the sampled footage.
        accent="#"+"".join(f"{round(185+x*.25):02x}" for x in rgb)
    name=token(spec.get("name",platform));brand=token(spec.get("brand","unbranded"))
    brand_assets={}
    font=spec.get("font","Nirmala UI")
    if font not in ("Nirmala UI","Arial","Georgia"):raise ValueError("Unsupported caption font")
    for kind,item in spec.get("brand_assets",{}).items():
        if kind not in ("watermark","intro","outro"):raise ValueError("Unsupported brand asset")
        if not isinstance(item,dict) or not item.get("rights"):raise ValueError("Asset needs rights provenance")
        path=Path(item["path"]).resolve(strict=True)
        if (not path.is_relative_to((BASE/"brands"/brand).resolve()) or digest(path)!=item["sha256"] or
                path.suffix.lower() not in (".png",)):
            raise ValueError("Brand asset outside authorized scope or changed")
        brand_assets[kind]=path
    assets=timeline["tracks"]["broll"] if profile[3] else []
    for item in assets:
        if digest(Path(item["path"]))!=item["sha256"]:raise ValueError("Visual asset hash mismatch")
    key=fingerprint(spec,memory["space"],accent,profile,export,digest(folder/"timeline.json"),digest(folder/"caption-map.json"),
                    digest(picture),plan["source_sha256"],digest(folder/(script+".ass")),
                    digest(Path(__file__)),digest(PROJECT/"tools/production_brand.py"))
    work=BASE/"deliveries"/brand/key[:20];work.mkdir(parents=True,exist_ok=True)
    target=work/(name+".mp4")
    receipt=work/"receipt.json"
    import msvcrt
    with (work/"job.lock").open("a+b") as lock:
        if not lock.tell():lock.write(b"1");lock.flush()
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        if receipt.is_file() and target.is_file() and (work/"quality.json").is_file() and all(read(work/"quality.json")["checks"].values()) and read(receipt)["sha256"]==digest(target):
            return dict(path=str(target),cached=True)
        start=time.perf_counter()
        exact=subtitles(folder,work,cues,timeline,script,profile,accent,export["safe_margin_pct"],font)
        metrics=audio(folder,work,timeline,source,profile[4],[s["start"] for s in assets])
        args=["-filter_complex_threads","2","-i",picture,"-i",work/"mix.wav"]
        graph=[f"[0:v]scale={w}:{h},fps={fps},eq=saturation={profile[6]}[v0]"];last="v0"
        for i,row in enumerate(assets,2):
            args+=["-i",row["path"]];alpha=Path(row["path"]).suffix==".mov"
            scale=f"{w//2}:{h//2}" if alpha else f"{w}:{h}"
            a,b=row["start"],row["end"]
            graph.append(f"[{i}:v]scale={scale},setpts=PTS-STARTPTS+{a}/TB[l{i}]")
            graph.append(f"[{last}][l{i}]overlay=x=0:y={round(h*.38) if alpha else 0}:enable='between(t,{a},{b})':eof_action=pass:repeatlast=0[v{i}]");last=f"v{i}"
        for kind,path in brand_assets.items():
            idx=len(args)  # graph labels are independent of input indexes
            input_index=args.count("-i")
            args+=["-i",path]
            when={"watermark":"1","intro":"lt(t,1.2)","outro":f"gt(t,{max(0,dur-1.2)})"}[kind]
            graph.append(f"[{input_index}:v]scale={w//6}:-1[brand{idx}]")
            graph.append(f"[{last}][brand{idx}]overlay=x=W-w-W*0.08:y=H*0.09:enable='{when}'[vbrand{idx}]")
            last=f"vbrand{idx}"
        graph.append(f"[{last}]ass={script}.ass[v]")
        partial=work/"render.partial.mp4"
        try:
            metrics["encode"]=media(work,"encode",[*args,"-filter_complex",";".join(graph),"-map","[v]","-map","1:a","-t",str(dur),
                "-c:v",export["video"],"-threads","3","-preset","veryfast","-b:v",str(export["kbps"])+"k","-pix_fmt","yuv420p",
                "-c:a",export["audio"],"-b:a",str(export["audio_kbps"])+"k","-ar","48000","-movflags","+faststart",partial])
            with slot(POLICY):qc=inspect(partial,w,h,fps,timeline,dict(path=str(source),sha256=plan["source_sha256"],probe=probe(source)),script)
            save(work/"quality.json",qc)
            if not all(qc["checks"].values()):raise ValueError(str(qc["checks"]))
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        save(receipt,dict(sha256=digest(target),memory=memory,spec=spec,profile=export,accent=accent,word_timed_cues=exact,total_cues=len(cues),
              metrics=metrics,wall_seconds=time.perf_counter()-start,source_sha256=plan["source_sha256"],revision=folder.name))
        return dict(path=str(target),cached=False)

def batch(manifest):
    rows=manifest["jobs"]
    ids=[token(j["id"]) for j in rows]
    if not rows or len(ids)!=len(set(ids)):raise ValueError("Expected unique job IDs")
    folder=BASE/"batches"/token(manifest["name"]);folder.mkdir(parents=True,exist_ok=True)
    report={}
    import msvcrt
    with (folder/"queue.lock").open("a+b") as lock:
        if not lock.tell():lock.write(b"1");lock.flush()
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        for row in rows:
            ident=row["id"]
            save(folder/"progress.json",dict(active=ident,finished=report))
            try:
                job=dict(row["job"])
                job.setdefault("name",ident)
                report[ident]=dict(status="passed",**finish(job))
            except (OSError,ValueError,RuntimeError,KeyError,TypeError,TimeoutError,MemoryError,subprocess.SubprocessError) as exc:
                report[ident]=dict(status="failed",error=str(exc))
            save(folder/"summary.json",report)
        save(folder/"progress.json",dict(active=None,finished=report))
    return report

def main(argv):
    import sys
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="op",required=True)
    for op in ("finish","batch","reference"):
        p=sub.add_parser(op);p.add_argument("file",type=Path)
    a=parser.parse_args(argv)
    if a.op=="reference":
        from production_reference import analyze
        result=analyze(a.file)
    else:result=(finish if a.op=="finish" else batch)(read(a.file))
    print(json.dumps(result,indent=2,ensure_ascii=True))
    if a.op=="batch" and any(r["status"]!="passed" for r in result.values()):raise SystemExit(1)


