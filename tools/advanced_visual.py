"""Reviewed Phase 7 adapters. Scene JSON selects an operation, never an executable."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from functools import lru_cache
from jsonschema import validate
from PIL import Image
import numpy as np
from route_engine import ROOT,PROJECT,execute,fingerprint,read,save,digest,probe,valid_clip
from studio_memory import confined

DATA=ROOT/"advanced"
PY=DATA/"venv/Scripts/python.exe"
BLENDER=Path.home()/"AppData/Local/Programs/Blender/blender-5.2.3-windows-x64/blender.exe"
IDS={"linked-rings":"blender.blender","relationship":"manimcommunity.manim","network":"manimcommunity.manim","face-reframe":"opencv.opencv"}
RELEASE={"linked-rings":"5.2.3","relationship":"0.19.0","network":"0.19.0","face-reframe":"4.12.0.88"}
def health(op):
    if op=="linked-rings":return BLENDER.is_file()
    return PY.is_file() and (DATA/"venv/Lib/site-packages"/("cv2" if op=="face-reframe" else "manim")).is_dir()
def run_local(cmd,work,log,policy):
    # Allow transient contention to subside. Preserve the studio's RAM floor.
    deadline=time.monotonic()+min(120,policy["queue_timeout"])
    while True:
        try:return execute(cmd,work,log,policy)
        except MemoryError as exc:
            if str(exc)!="insufficient available RAM" or time.monotonic()>=deadline:raise
            time.sleep(4)
def asset(scene,w,h,policy,source=None):
    spec=scene["advanced"]
    validate(spec,read(PROJECT/"config/advanced-scene.schema.json"))
    op=spec["operation"];frames=round((scene["end"]-scene["start"])*30)
    if not 2<=frames<=300:raise ValueError("advanced scene duration outside 2..300 frames")
    if not health(op):raise RuntimeError("local advanced runtime missing")
    if op=="face-reframe" and (source is None or not Path(source).is_file()):raise ValueError("authorized source required")
    script=PROJECT/"tools"/("advanced_blender.py" if op=="linked-rings" else "advanced_worker.py")
    params=dict(spec,w=w,h=h,frames=frames,device=spec.get("device","CPU"))
    if op=="face-reframe":
        params["source"]=str(Path(source).resolve())
        model=DATA/"yunet.onnx"
        if not model.is_file() or digest(model)!=read(PROJECT/"config/phase7-face-model.json")["sha256"]:raise ValueError("unverified face model")
    key=fingerprint(params,digest(script),digest(Path(__file__)),RELEASE[op],digest(Path(source)) if op=="face-reframe" else None)
    DATA.mkdir(exist_ok=True);directory=confined(ROOT,"advanced/assets/"+key)
    target=directory/("asset.mov" if op=="linked-rings" else "asset.mp4");receipt=directory/"receipt.json"
    def cached():
        if receipt.exists() and target.exists():
            old=read(receipt)
            if old["sha256"]==digest(target):return target,dict(old,cached=True)
    prior=cached()
    if prior:return prior
    directory.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        d=Path(tmp);f=d/"params.json";save(f,params)
        cmd=[BLENDER,"-b","--factory-startup","--disable-autoexec","--python-exit-code","1","-P",script,"--",f] if op=="linked-rings" else [PY,"-I","-B",script,f]
        m=run_local(cmd,d,d/"worker.log",policy)
        output=d/target.name
        if op=="linked-rings":
            first=Image.open(d/"frames/0001.png").convert("RGBA")
            alpha=np.asarray(first)[:,:,3]
            if alpha.min()!=0 or alpha.max()!=255:raise ValueError("missing transparent or opaque pixels")
            m["alpha_edges"]=int(((alpha>0)&(alpha<255)).sum())
            m["encode"]=run_local(["ffmpeg","-v","error","-framerate","30","-i",d/"frames/%04d.png","-c:v","qtrle","-pix_fmt","argb",output],d,d/"encode.log",policy)
            stream=next(s for s in probe(output)["streams"] if s["codec_type"]=="video")
            if (stream["width"],stream["height"],int(stream["nb_frames"]),stream["pix_fmt"],stream["avg_frame_rate"])!=(w,h,frames,"argb","30/1"):raise ValueError("invalid alpha stream")
            run_local(["ffmpeg","-v","error","-xerror","-i",output,"-f","null","-"],d,d/"decode.log",policy)
        else:valid_clip(output,w,h,30,frames)
        m.update(engine=IDS[op],runtime_version=RELEASE[op],operation=op,width=w,height=h,fps=30,frames=frames,decoded=True,sha256=digest(output),cached=False)
        if op=="face-reframe":m["single_face_samples"]=read(d/"tracking.json")["valid_samples"]
        save(d/"receipt.json",m)
        # Publish as one directory. Concurrent equivalent writers reuse the winner.
        try:d.rename(directory)
        except OSError:
            existing=cached()
            if existing:return existing
            raise
        return target,m
def preflight():
    result={}
    for op in ("relationship","network","face-reframe","linked-rings"):
        for device in (("CPU","GPU") if op=="linked-rings" else ("CPU",)):
            spec=dict(operation=op)
            if op in ("network","relationship"):spec["labels"]=["Input","क्रिया","Output"]
            if op=="face-reframe":spec["source_start"]=4
            if op=="linked-rings":spec["device"]=device
            source=None  # Face tests require a separate authorized input.
            try:
                p,m=asset(dict(advanced=spec,start=0,end=.6),360,640,read(PROJECT/"config/routing-policy.json"),source)
                result[op+"-"+device]=dict(file=str(p),metrics=m)
            except Exception as exc:result[op+"-"+device]=dict(error=str(exc))
            save(DATA/"qualification.json",result);print(op,device,result[op+"-"+device].get("error","passed"),flush=True)
if __name__=="__main__":preflight()

def evidence(op,device="CPU"):
    if not health(op):return None
    files=[DATA/(op+"-test.json"),DATA/"manim-tests.json",DATA/"qualification.json"]
    for f in files:
        if not f.is_file():continue
        data=read(f);row=data.get(op,data.get(op+"-"+device,data))
        if not isinstance(row,dict) or not row.get("file"):continue
        path=Path(row["file"]).resolve()
        if not path.is_relative_to(DATA.resolve()) or not path.is_file():continue
        params=read(path.parent/"params.json")
        if params["operation"]==op and params.get("device","CPU")==device and row["metrics"].get("decoded") and digest(path)==row["metrics"]["sha256"]:return row
    return None

def select(scene,reg,policy,base):
    spec=scene["advanced"];op=spec["operation"];tool=IDS[op]
    row=evidence(op,spec.get("device","CPU"))
    base["candidates"]=[c for c in base["candidates"] if c["tool"]=="original"]
    if policy.get("advanced_operations",{}).get(op)==tool and row and reg[tool]["state"]=="verified" and reg[tool]["cost_usd"]==0 and policy["budget_usd"]>=0:
        base["candidates"].insert(0,dict(tool=tool,operation=op,scores=dict(quality=None,suitability=1,cost=1,speed=None),score=.4,benchmark_proxy_s=row["metrics"]["elapsed_s"]))
    else:base["rejected"][tool]="missing qualified local operation and runtime"
    base["chosen"]=base["candidates"][0]["tool"]
    return base
