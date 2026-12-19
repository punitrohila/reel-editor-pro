"""Bounded local rendering of declarative compositions and reviewed Opus modules."""
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager

import psutil
from studio import ROOT, digest, probe, read, save

PROJECT=Path(__file__).resolve().parents[1]
MOTION=ROOT/"motion"
RT=MOTION/"runtime"
HOME=ROOT/"routing"
CHROME=Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
NODE=MOTION/"node-v22.23.4-win-x64/node.exe"
TEMPLATES={"iso-bar-chart":("isoBarChart","data"),"node-network":("nodeNetwork","data"),
           "bar-race":("barRace","data")}
BASELINE={"iso-bar-chart","node-network"}


def fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def environment():
    env=os.environ.copy()
    env.update(PATH=str(NODE.parent)+os.pathsep+env["PATH"],HYPERFRAMES_BROWSER_PATH=str(CHROME),
        DO_NOT_TRACK="1",REMOTION_DISABLE_TELEMETRY="1",npm_config_offline="true",HF_HUB_OFFLINE="1")
    return env


@contextmanager
def slot(policy):
    HOME.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    with (HOME/"worker.lock").open("a+b") as f:
        if not f.tell(): f.write(b"1");f.flush()
        while True:
            f.seek(0)
            try: msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1);break
            except OSError:
                if time.monotonic()-started>policy["queue_timeout"]: raise TimeoutError("render queue timeout")
                time.sleep(.5)
        try:
            if psutil.virtual_memory().available/2**20<policy["min_free_mib"]:
                raise MemoryError("insufficient available RAM")
            yield round(time.monotonic()-started,3)
        finally:
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def execute(cmd,cwd,log,policy):
    with slot(policy) as wait, log.open("w",encoding="utf8") as out:
        start=time.monotonic();peak=0
        proc=subprocess.Popen(list(map(str,cmd)),cwd=cwd,env=environment(),stdout=out,stderr=subprocess.STDOUT)
        try:
            while proc.poll() is None:
                rss=0
                try:
                    root=psutil.Process(proc.pid)
                    processes=[root,*root.children(recursive=True)]
                except psutil.NoSuchProcess:
                    continue
                for child in processes:
                    try:rss+=child.memory_info().rss
                    except psutil.Error:pass
                peak=max(peak,rss/2**20)
                if peak>policy["process_tree_mib"]:raise MemoryError("process-tree RAM limit")
                if time.monotonic()-start>policy["render_timeout"]:raise TimeoutError("renderer timeout")
                time.sleep(.3)
            if proc.returncode:raise RuntimeError(log.read_text(encoding="utf8",errors="replace")[-2500:])
        finally:
            if proc.poll() is None:
                subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"],capture_output=True)
                proc.wait(timeout=20)
    return dict(queue_wait_s=wait,elapsed_s=round(time.monotonic()-start,3),peak_tree_mib=round(peak),
                gpu_pct=None)


def valid_clip(path,w,h,fps,frames):
    stream=next(s for s in probe(path)["streams"] if s["codec_type"]=="video")
    if (stream["width"],stream["height"],stream["avg_frame_rate"],int(stream["nb_frames"]))!=(w,h,f"{fps}/1",frames):
        raise ValueError("renderer output geometry, rate or duration mismatch")
    # A successful exit or a valid header is insufficient. Decode the complete video.
    check=subprocess.run(["ffmpeg","-hide_banner","-nostats","-xerror","-i",str(path),"-map","0:v:0",
                    "-vf","scale=320:-2,blackdetect=d=0.15:pix_th=0.10","-f","null","-"],
                   check=True,capture_output=True,text=True,errors="replace",timeout=180)
    if "black_start:" in check.stderr:raise ValueError("motion contains an extended near-black interval")
    return dict(width=w,height=h,fps=fps,frames=frames,decoded=True)


def render_asset(scene,engine,w,h,fps,cache,policy,source=None):
    frames=round((scene["end"]-scene["start"])*fps)
    if frames<2:raise ValueError("motion requires at least two frames")
    code=(PROJECT/"router/draw.js").read_text(encoding="utf-8-sig")
    template=scene.get("template") if engine=="remotion" and scene["visual"]=="template" else None
    content=dict(scene.get("composition",{}),font=scene.get("font","Nirmala UI"))
    photos=content.get("source_panels",[])
    if photos and (not source or not Path(source).is_file()):raise ValueError("authorized source frame unavailable")
    font_files={"Nirmala UI":("Nirmala.ttc","Nirmala.ttf"),"Georgia":("georgia.ttf",),"Consolas":("consola.ttf",)}
    if not template and not any((Path(os.environ["WINDIR"])/"Fonts"/f).is_file() for f in font_files[content["font"]]):
        raise ValueError("requested font unavailable")
    key=fingerprint(engine,content,template,scene.get("props"),frames,w,h,fps,code,
                    digest(Path(__file__)),digest(PROJECT/"docs/phase3-package-lock.json"),digest(Path(source)) if photos else None)
    d=cache/key;d.mkdir(parents=True,exist_ok=True)
    # Serialize publication per content key across different jobs as well as revisions.
    with (d/"asset.lock").open("a+b") as lock:
        if not lock.tell():lock.write(b"1");lock.flush()
        deadline=time.monotonic()+policy["queue_timeout"]
        while True:
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);break
            except OSError:
                if time.monotonic()>=deadline:raise TimeoutError("asset queue timeout")
                time.sleep(.25)
        return _build_asset(d,scene,engine,w,h,fps,frames,code,template,content,photos,policy,source)

def _build_asset(d,scene,engine,w,h,fps,frames,code,template,content,photos,policy,source):
    target=d/"clip.mp4"; receipt=d/"receipt.json"
    if receipt.exists() and target.exists():
        old=read(receipt)
        if old["sha256"]==digest(target):return target,dict(old,cached=True)
    # Build under runtime so the bundler resolves its pinned node_modules.
    with tempfile.TemporaryDirectory(dir=RT,prefix="route-") as tmp:
        work=Path(tmp); output=work/"output.mp4"
        if engine=="hyperframes":
            if not content.get("layers"):raise ValueError("missing custom composition")
            shutil.copy2(RT/"node_modules/gsap/dist/gsap.min.js",work/"gsap.js")
            seconds=frames/fps
            html=f'<html><head><meta charset="utf-8"><style>*{{margin:0}}</style></head><body><main data-composition-id="scene" data-start="0" data-duration="{seconds}" data-width="{w}" data-height="{h}" data-fps="{fps}"><canvas width="{w}" height="{h}"></canvas></main><script src="gsap.js"></script><script src="scene.js"></script></body></html>'
            (work/"index.html").write_text(html,encoding="utf8")
            js=code+"\nconst design="+json.dumps(content)+";const state={t:0};const paint=()=>drawScene(document.querySelector('canvas'),design,state.t);paint();window.__timelines={scene:gsap.timeline({paused:true}).to(state,{t:"+str(seconds)+",duration:"+str(seconds)+",ease:'none',onUpdate:paint})};"
            (work/"scene.js").write_text(js,encoding="utf8")
            cmd=[RT/"node_modules/.bin/hyperframes.cmd","render",".","--fps",str(fps),"--quality","standard","--workers","1","--output",output]
        elif engine=="remotion":
            header="import React,{useRef,useLayoutEffect} from 'react';import {registerRoot,Composition,useCurrentFrame} from 'remotion';"
            if template:
                if template not in TEMPLATES:raise ValueError("unreviewed template module")
                export,category=TEMPLATES[template];folder=work/"opus/motions"/category;folder.mkdir(parents=True)
                shutil.copytree(RT/"opus-study/opus/core",work/"opus/core")
                src=MOTION/"upstream/opus-motion-library/src/motions"/category/(template+".tsx")
                shutil.copy2(src,folder/src.name)
                body=f"import {{{export} as def}} from './opus/motions/{category}/{template}';const props="+json.dumps(scene["props"])+";const C=()=>React.createElement(def.component,{...def.defaultProps,...props});"
            else:
                body=code+"\nconst design="+json.dumps(content)+";function C(){const ref=useRef(null),f=useCurrentFrame();useLayoutEffect(()=>{drawScene(ref.current,design,f/"+str(fps)+")},[f]);return <canvas ref={ref} width={"+str(w)+"} height={"+str(h)+"}/>;}"
            (work/"entry.tsx").write_text(header+"\n"+body+f"\nregisterRoot(()=><Composition id='Scene' component={{C}} width={{{w}}} height={{{h}}} fps={{{fps}}} durationInFrames={{{frames}}}/>);",encoding="utf8")
            cmd=[RT/"node_modules/.bin/remotion.cmd","render","entry.tsx","Scene",output,
                 "--concurrency=1","--browser-executable="+str(CHROME)]
        else:raise ValueError("unsupported adapter")
        for f in work.iterdir():
            if f.is_file() and f.suffix in (".tsx",".html",".js") and f.name!="gsap.js":shutil.copy2(f,d/f.name)
        metrics=execute(cmd,work,d/"render.log",policy)
        if photos and not template:
            inputs=["ffmpeg","-y","-v","error","-i",output]
            graph=[]
            for i,panel in enumerate(photos,1):
                stamp=panel["source_second"]
                still=work/f"frame-{i}.png"
                execute(["ffmpeg","-y","-v","error","-ss",str(stamp),"-i",source,"-frames:v","1",still],work,d/f"frame-{i}.log",policy)
                if not still.is_file():raise ValueError("source frame outside video")
                inputs.extend(["-i",still])
                pw,ph=[round(panel[k]*w/540/2)*2 for k in ("w","h")]
                graph.append(f"[{i}:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph}[p{i}]")
                x,y,dx,dy=[panel.get(k,0)*w/540 for k in ("x","y","dx","dy")]
                base="0:v" if i==1 else f"v{i-1}"
                graph.append(f"[{base}][p{i}]overlay=x='{x}+{dx}*t/{frames/fps}':y='{y}+{dy}*t/{frames/fps}'[v{i}]")
            layered=work/"layered.mp4"
            metrics["composite"]=execute(inputs+["-filter_complex_threads","2","-filter_complex",";".join(graph),"-map",f"[v{len(photos)}]","-frames:v",str(frames),"-pix_fmt","yuv420p","-c:v","libx264",layered],work,d/"composite.log",policy)
            layered.replace(output)
        metrics.update(valid_clip(output,w,h,fps,frames))
        shutil.move(output,target)
    metrics.update(sha256=digest(target),cached=False,engine=engine)
    save(receipt,metrics)
    return target,metrics

