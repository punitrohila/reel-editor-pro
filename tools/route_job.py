"""Agent-assisted scene router. All time ranges in the director brief use output seconds."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

from jsonschema import validate
from route_engine import HOME, PROJECT, ROOT, MOTION, digest, execute, fingerprint, probe, read, render_asset, save, slot
from route_policy import CFG, catalog, health, registry, routes, skills
from studio_qc import inspect
from studio_render import build_project, captions

DAG={"inspect":[],"transcript":["inspect"],"direction":["transcript"],"route":["direction"],
     "assets":["route"],"picture":["direction"],"captions":["direction"],"preview":["assets","picture","captions"],
     "preview_qc":["preview"],"final":["preview_qc"],"final_qc":["final"]}

BUILD=[digest(PROJECT/"tools"/n) for n in ("route_job.py","route_engine.py","route_policy.py","studio_qc.py","studio_render.py")]


def emit(folder,stage,**event):
    with (folder/"events.jsonl").open("a",encoding="utf8") as f:
        f.write(json.dumps(dict(schema=1,job=folder.name,stage=stage,time=time.time(),**event),ensure_ascii=False)+"\n")


def validate_plan(job,plan):
    validate(plan,read(CFG/"scene-requirements.schema.json"))
    src=read(job/"source.json");original=Path(src["path"]).resolve(strict=True)
    if plan["source_sha256"]!=src["sha256"] or digest(original)!=src["sha256"]:raise ValueError("source digest mismatch")
    for filename in ("review-words.json","words.json"):
        f=job/filename
        if f.is_file() and digest(f)==plan["words_sha256"]:break
    else:raise ValueError("transcript digest mismatch")
    native,timeline=build_project(plan,src,read(f))
    visual_duration=min(float(s.get("duration",src["probe"]["format"]["duration"])) for s in src["probe"]["streams"] if s["codec_type"]=="video")
    if plan["mode"]=="full-content-edit" and abs(timeline["duration"]-visual_duration)>.05:
        if not plan.get("allow_trim"):raise ValueError("full-content mode requires complete footage; use highlight-extraction for selected ranges")
    if plan["style"]=="reference-based" and not plan.get("reference"):raise ValueError("reference style requires a description")
    last=0;ids=set()
    for s in plan["scenes"]:
        if s["id"] in ids or s["start"]<last or not s["start"]<s["end"]<=timeline["duration"]+.0001:
            raise ValueError("invalid scene duration, overlap or duplicate id")
        ids.add(s["id"]);last=s["end"]
        for layer in s.get("composition",{}).get("layers",[]):
            if layer["kind"]=="text" and not layer.get("text"):raise ValueError("empty text layer")
            if any(abs(layer.get(k,0))>5000 for k in ("x","y","w","h","dx","dy")):raise ValueError("layer exceeds coordinate bounds")
    return src,original,native,timeline


def picture(folder,original,cuts,timeline,w,h,policy):
    from tools.video.video_compose import VideoCompose
    from studio import UPSTREAM
    edit=dict(version="1.0",cuts=cuts,renderer_family="presenter",render_runtime="ffmpeg",
              metadata=dict(compose_target=dict(width=w,height=h,fit="cover"),target_duration_seconds=timeline["duration"]))
    manifest=dict(version="1.0",assets=[dict(id="original",path=str(original),scene_id="source",
        type="video",source_tool="user",license="authorized local processing")])
    for name,obj in (("edit_decisions",edit),("asset_manifest",manifest)):
        validate(obj,read(UPSTREAM/f"schemas/artifacts/{name}.schema.json"))
        save(folder/(name+".json"),obj)
    target=folder/"picture.mp4";receipt=folder/"picture-receipt.json"
    if receipt.exists() and target.is_file() and read(receipt)["sha256"]==digest(target):return target
    # Native operation runs inside a monitored subprocess in the same serialized queue.
    result=folder/"native-result.json"
    result.unlink(missing_ok=True)
    m=execute([sys.executable,"-B",str(Path(__file__).resolve()),"_picture",folder],folder,folder/"picture.log",policy)
    outcome=read(result)
    if outcome["success"] is not True or outcome["review"].get("status")!="pass":raise RuntimeError(str(outcome))
    probe(target)
    save(receipt,dict(sha256=digest(target),**m));emit(folder,"picture",tool="openmontage",metrics=m,success=True)
    return target


def native_worker(folder):
    from tools.video.video_compose import VideoCompose
    target=folder/"picture.mp4"
    r=VideoCompose().execute(dict(operation="render",edit_decisions=read(folder/"edit_decisions.json"),
        asset_manifest=read(folder/"asset_manifest.json"),output_path=str(target)))
    save(folder/"native-result.json",dict(success=r.success,error=r.error,review=(r.data or {}).get("final_review",{})))


def export(folder,plan,src,original,timeline,pic,assets,size,policy,label):
    target=folder/(label+".mp4");report=folder/(label+"-qc.json");receipt=folder/(label+"-receipt.json")
    key=fingerprint(digest(pic),[(s["id"],digest(p)) for s,p in assets],digest(folder/(plan["script"]+".ass")),size)
    if receipt.exists() and target.is_file() and report.is_file():
        rec=read(receipt)
        if rec["key"]==key and rec["sha256"]==digest(target) and all(read(report)["checks"].values()):
            emit(folder,label,cached=True,success=True);return
    w,h=size
    cmd=["ffmpeg","-y","-v","error","-filter_complex_threads","2","-i",pic,"-i",original]
    graph=[f"[0:v]scale={w}:{h},fps=30[v0]"];last="v0"
    for i,(s,path) in enumerate(assets,2):
        cmd+=["-i",path]
        a,b=s["start"],s["end"]
        scale=f"{w}:{h}";position=""
        if s.get("advanced",{}).get("operation")=="linked-rings":
            scale=f"{w//2}:{h//2}";position=f"x=0:y={round(h*.38)}:"
        graph.append(f"[{i}:v]scale={scale},fps=30,setpts=PTS-STARTPTS+{a}/TB[l{i}]")
        graph.append(f"[{last}][l{i}]overlay={position}enable='between(t,{a},{b})':eof_action=pass:repeatlast=0[v{i}]")
        last="v"+str(i)
    graph.append(f"[{last}]ass={plan['script']}.ass[outv]")
    labels=[]
    for i,cut in enumerate(timeline["retained"]):
        a,b=cut["source"];graph.append(f"[1:a:0]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]");labels.append(f"[a{i}]")
    graph.append("".join(labels)+f"concat=n={len(labels)}:v=0:a=1,loudnorm=I=-16:LRA=11:TP=-1.5[outa]")
    tmp=folder/(label+".partial.mp4")
    cmd+=["-filter_complex",";".join(graph),"-map","[outv]","-map","[outa]","-c:v","libx264","-threads","3",
          "-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-ar","48000","-c:a","aac","-t",str(timeline["duration"]),"-movflags","+faststart",tmp]
    metrics=execute(cmd,folder,folder/(label+".log"),policy)
    try:
        with slot(policy):q=inspect(tmp,w,h,30,timeline,src,plan["script"])
        save(report,q)
        if not all(q["checks"].values()):raise ValueError(str(q["checks"]))
        tmp.replace(target);save(receipt,dict(key=key,sha256=digest(target),metrics=metrics))
        emit(folder,label,success=True,tool="ffmpeg",metrics=metrics,checks=q["checks"])
    finally:tmp.unlink(missing_ok=True)


def memory_plan(plan,policy,usage,trial,space="studio",brand="",project="",language="",instructions=None,budget=3600):
    from studio_memory import Store
    from memory_context import context,direct,experienced
    from visual_brief import prepare
    plan=prepare(plan)
    store=Store(space)
    scope=dict(project=project or plan["source_sha256"],brand=brand,content=plan["category"],style=plan["style"],language=language)
    query=" ".join(s["visual"]+" "+s["topic"]+" "+s["intent"] for s in plan["scenes"])
    ctx=context(store,**scope,query=query,instructions=instructions,budget=budget)
    revised=direct(plan,ctx)
    from memory_context import resolve_assets
    resolve_assets(store,revised,scope,ctx)
    decisions={s["id"]:experienced(store,routes(s,revised["style"],policy,usage,trial),s,policy,scope) for s in revised["scenes"]}
    # An approved instruction to retain the speaker also suppresses optional authored inserts.
    if ctx["rules"].get("visual.strategy",{}).get("value")=="speaker":
        for scene in revised["scenes"]:
            if scene.pop("advanced",None):
                decisions[scene["id"]]=routes(scene,revised["style"],policy,usage,trial)
    from evolution import Evolution,active_routes
    engine=Evolution(space)
    try:active_routes(engine,revised,decisions,scope)
    finally:engine.db.close()
    return store,scope,ctx,revised,decisions

def workflow(job,plan,policy,usage="evaluation",trial=False,**memory):
    store,scope,ctx,plan,decisions=memory_plan(plan,policy,usage,trial,**memory)
    from evolution import Evolution,analyze
    engine=Evolution(store.folder.name)
    for _,package in engine.installed("workflow",scope["brand"],scope["project"]):
        ceiling=read(package/"workflow.json")["process_tree_mib"]
        policy=dict(policy,process_tree_mib=min(ceiling,policy["process_tree_mib"]))
    src,original,cuts,timeline=validate_plan(job,plan)
    folder=HOME/"jobs"/fingerprint(plan,scope,store.folder.name,ctx["rules"],decisions,policy,usage,trial,BUILD,digest(CFG/"tool-registry.json"),digest(CFG/"template-evidence.json"),digest(PROJECT/"router/draw.js"))[:24]
    folder.mkdir(parents=True,exist_ok=True);print(folder,flush=True)
    # One writer per revision; OS releases the lock if a worker crashes.
    import msvcrt
    with (folder/"job.lock").open("a+b") as f:
        if not f.tell():f.write(b"1");f.flush()
        f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        try:
            save(folder/"state.json",dict(status="running",dependencies=DAG))
            save(folder/"memory-context.json",dict(space=store.folder.name,scope=scope,context=ctx))
            save(folder/"direction.json",plan);captions(folder,plan,timeline)
            w,h=1080,1920
            pic=picture(folder,original,cuts,timeline,w,h,policy)
            assets=[];log=[]
            for scene in plan["scenes"]:
                dec=decisions[scene["id"]]
                if dec.get("template"):scene=dict(scene,template=dec["template"])
                dec["attempts"]=[];log.append(dec)
                for candidate in dec["candidates"]:
                    tool=candidate["tool"]
                    if tool=="original":
                        dec["actual"]=tool;break
                    try:
                        if "advanced" in scene:
                            from advanced_visual import asset
                            divisor=2 if scene["advanced"]["operation"]=="linked-rings" else 1
                            p,m=asset(scene,w//divisor,h//divisor,policy,original)
                        else:p,m=render_asset(scene,tool,w,h,30,HOME/"assets",policy,original)
                        dec["attempts"].append(dict(tool=tool,success=True,metrics=m,file=str(p)))
                        assets.append((scene,p));dec["actual"]=tool
                        if candidate["operation"]=="template":
                            dec["verified_template"]=scene["template"]
                        break
                    except (OSError,RuntimeError,ValueError,TimeoutError,MemoryError,subprocess.SubprocessError) as exc:
                        dec["attempts"].append(dict(tool=tool,success=False,error=str(exc)))
                dec["recovery"]=dec["actual"]!=dec["chosen"]
                emit(folder,"route",source=src["sha256"],category=plan["category"],user_feedback=None,decision=dec)
                save(folder/"routes.json",log)
            timeline["tracks"]["broll"]=[dict(scene=s["id"],path=str(p),start=s["start"],end=s["end"],
                        source_width=probe(p)["streams"][0]["width"],source_height=probe(p)["streams"][0]["height"],fps=30,sha256=digest(p)) for s,p in assets]
            save(folder/"timeline.json",timeline)
            for label,size in (("preview",(360,640)),("final",(w,h))):
                export(folder,plan,src,original,timeline,pic,assets,size,policy,label)
            prior=store.search(**scope,category="error",query="delivery quality inspection",limit=8)
            checks=read(folder/"final-qc.json")["checks"]
            save(folder/"memory-quality.json",{"previous":[dict(id=r["id"],current_checks={k:checks.get(k) for k in r["payload"].get("failed_checks",[])}) for r in prior],
                                               "human_approval":None})
            save(folder/"state.json",dict(status="passed",dependencies=DAG,aesthetic_approval=None))
        except Exception as exc:
            save(folder/"state.json",dict(status="failed",error=str(exc),dependencies=DAG))
            emit(folder,"failure",success=False,error=str(exc))
            from studio_memory import record
            # Keep raw tool messages in the local job. Index only their signature and type.
            sig=fingerprint(type(exc).__name__,str(exc))
            store.put(record("error","job failure "+type(exc).__name__,dict(signature=sig,revision=folder.name,tags=plan["style"]),
                             str(folder/"state.json")+"#"+sig,scope="project",project=scope["project"],brand=scope["brand"],source="observed",approval="observed"))
            raise
    from memory_import import ingest_job
    with store.tx():ingest_job(store,folder,brand=scope["brand"],project=scope["project"])
    try:analyze(engine,scope,folder.name)
    except (OSError,ValueError,RuntimeError,__import__("sqlite3").Error) as exc:
        save(folder/"improvement-analysis-error.json",dict(type=type(exc).__name__,message=str(exc)))
    finally:engine.db.close()
    store.db.close()
    return folder


import subprocess
if __name__=="__main__" and sys.argv[1]=="_picture":native_worker(Path(sys.argv[2]))

