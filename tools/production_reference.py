"""Measure a local reference. Store editorial interpretation separately from pixel evidence."""
from pathlib import Path
import subprocess
import av
import numpy as np
from route_engine import ROOT,read,save,digest,probe

def analyze(path):
    path=Path(path).resolve(strict=True)
    if not path.is_file():raise ValueError("Expected local video")
    info=probe(path);duration=float(info["format"]["duration"])
    previous=None;hist=None;colors=[];edges=[];motion=[];cuts=[]
    next_sample=0
    with av.open(str(path)) as container:
        for frame in container.decode(video=0):
            if frame.time is None or frame.time+0.001<next_sample:continue
            next_sample=frame.time+.245
            rgb=frame.reformat(width=72,height=128,format="rgb24").to_ndarray().astype(float)
            current=np.concatenate([np.histogram(ch,bins=16,range=(0,256))[0] for ch in rgb.transpose(2,0,1)])
            current=current/current.sum()
            colors.append(rgb.mean(axis=(0,1)));edges.append(float((np.abs(np.diff(rgb.mean(axis=2),axis=1))>25).mean()))
            if previous is not None:
                motion.append(float(np.abs(rgb-previous).mean()))
                if np.abs(current-hist).sum()/2>.36:cuts.append(round(frame.time,3))
            hist=current;previous=rgb
    if not colors:raise ValueError("No video samples")
    measured=dict(duration_s=duration,samples=len(colors),mean_rgb=np.mean(colors,axis=0).round().astype(int).tolist(),
          cut_candidates=cuts,median_candidate_shot_s=float(np.median(np.diff([0,*cuts,duration]))),
          mean_horizontal_edge_fraction=round(float(np.mean(edges)),4),mean_frame_difference=round(float(np.mean(motion or [0])),2))
    streams=info["streams"];measured["audio"]=[{"codec":s["codec_name"],"sample_rate":s.get("sample_rate")} for s in streams if s["codec_type"]=="audio"]
    folder=path.parent
    provenance=None
    if path.name in ("preview.mp4","final.mp4"):
        rec=folder/(path.stem+"-receipt.json")
        if rec.is_file() and read(rec).get("sha256")==digest(path) and (folder/"timeline.json").exists():
            provenance=dict(caption_cues=len(read(folder/"caption-map.json")),broll=[
                [x["start"],x["end"]] for x in read(folder/"timeline.json")["tracks"]["broll"]],
                caption_style=next((x for x in (folder/(read(folder/"direction.json")["script"]+".ass")).read_text(encoding="utf-8-sig").splitlines() if x.startswith("Style:")),None))
    result=dict(source_sha256=digest(path),measured=measured,sidecar_evidence=provenance,
        confidence=dict(palette="sampled frame means",cuts="histogram threshold; flashes can produce false positives",caption="verified sidecar if present"),
        interpretation=dict(pacing="review candidate cuts before imitating pacing",typography="read sidecar or inspect manually",
              camera_and_transitions="Unresolved by frame differences",music_and_effects="Require listening; codec alone cannot distinguish sources"),
        approval="pending",reuse="measured attributes only")
    dest=ROOT/"production/references"/(result["source_sha256"]+".json");dest.parent.mkdir(parents=True,exist_ok=True)
    save(dest,result)
    return dict(path=str(dest),**result)
