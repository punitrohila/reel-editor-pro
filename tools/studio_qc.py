"""Measure the delivered file and compare aligned dialogue against original audio."""
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
from studio import digest, probe, read, run


def envelope(path,start,duration):
    pcm=subprocess.check_output(["ffmpeg","-v","error","-ss",str(start),"-i",str(path),
        "-t",str(duration),"-vn","-ac","1","-ar","8000","-f","f32le","pipe:1"],timeout=60)
    data=np.frombuffer(pcm,dtype="<f4")
    blocks=data[:len(data)//80*80].reshape(-1,80)
    return np.log(np.mean(blocks**2,axis=1)+1e-8)


def measure_alignment(source,target,segments):
    results=[]
    for cut in segments:
        a,b=cut["source"]
        length=min(2,(b-a)*0.55)
        if length<0.3:
            continue
        offset=(b-a-length)/2
        ref=envelope(source,a+offset,length)
        expected=cut["output"][0]+offset
        window=max(0,expected-0.20)
        test=envelope(target,window,length+0.40)
        scores=[]
        for i in range(len(test)-len(ref)+1):
            v=test[i:i+len(ref)]
            if ref.std()>0.05 and v.std()>0.05:
                scores.append((float(np.corrcoef(ref,v)[0,1]),i))
        if scores:
            corr,i=max(scores)
            results.append(dict(cut=cut["id"],offset_ms=round((window+i/100-expected)*1000),
                                correlation=round(corr,3)))
    return results


def inspect(target,width,height,fps,timeline,source,script):
    info=probe(target)
    video=next(s for s in info["streams"] if s["codec_type"]=="video")
    audio=next(s for s in info["streams"] if s["codec_type"]=="audio")
    log=run("ffmpeg","-hide_banner","-nostats","-i",target,"-vf",
        "scale=320:-2,blackdetect=d=0.15:pix_th=0.10,freezedetect=n=-60dB:d=1",
        "-af","loudnorm=I=-16:LRA=11:TP=-1.5:print_format=json","-f","null","-").stderr
    loud=json.loads(re.search(r'\{\s*"input_i".*?\}',log,re.S).group())
    black=re.findall(r"black_start:([\d.]+)",log)
    freezes=re.findall(r"freeze_start:\s*([\d.]+)",log)
    va=float(video["duration"])
    aa=float(audio["duration"])
    alignment=measure_alignment(source["path"],target,timeline["retained"])
    cues=read(target.parent/"caption-map.json")
    # Render caption-only frames on black to measure actual libass ink and margins.
    masks=run("ffmpeg","-hide_banner","-nostats","-f","lavfi","-i",
        f"color=black:s=270x480:r=10:d={va}","-vf",f"ass={script}.ass,bbox=min_val=72",
        "-f","null","-",cwd=target.parent,timeout=600).stderr
    bounds=[tuple(map(int,m)) for m in re.findall(r"x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)",masks)]
    box=[min(b[0] for b in bounds),min(b[2] for b in bounds),
         max(b[1] for b in bounds),max(b[3] for b in bounds)] if bounds else None
    checks=dict(codecs=(video["codec_name"],audio["codec_name"])==("h264","aac"),
         dimensions=(video["width"],video["height"])==(width,height),
         frame_rate=Fraction(video["avg_frame_rate"])==fps,
         duration=abs(va-timeline["duration"])<=0.12,av_duration_skew=abs(va-aa)<=0.10,
         source_hash=digest(Path(source["path"]))==source["sha256"],
         loudness=-18<=float(loud["input_i"])<=-14,true_peak=float(loud["input_tp"])<=-0.8,
         black_frames=not black,freeze_events=not freezes,
         caption_bounds=bool(box and box[0]>=13 and box[2]<=246 and box[1]>=35 and box[3]<=410),
         caption_time=all(0<=c["start"]<c["end"]<=va+1/fps for c in cues),
         aligned_speech=bool(alignment) and all(r["correlation"]>=0.75 and abs(r["offset_ms"])<=60 for r in alignment))
    return dict(checks=checks,source_duration=source["probe"]["format"]["duration"],
         output_duration=va,audio_duration=aa,measurement=loud,black_starts=black,
         freeze_starts=freezes,source_audio_comparisons=alignment,caption_box_270x480=box,
         caption_count=len(cues),expected_duration=timeline["duration"],streams=info["streams"])

