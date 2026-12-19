"""Ingest studio-owned local evidence. Keep transcripts and media in their original files."""
import hashlib
import json
from pathlib import Path
from studio_memory import BASE,dump,record
from memory_context import conditions,machine
from route_engine import HOME,MOTION,PROJECT,ROOT,digest,read
from route_policy import registry

def history(store):
    before=store.db.total_changes
    tools=registry()
    def fact(cat,key,payload,ref,**kw):
        r=record(cat,key,payload,str(ref),source="observed",approval="observed",**kw)
        return store.observe(r)
    with store.tx():
        for f in sorted((ROOT/"jobs").glob("*/history.jsonl")):
            src=f.parent/"source.json"
            if not src.exists():continue
            proj=read(src)["sha256"]
            for i,line in enumerate(f.read_text(encoding="utf-8-sig").splitlines()):
                row=json.loads(line);tool=row["tool"]
                fact("tool",tool,dict(result=row.get("health"),seconds=row.get("seconds"),peak_tree_mib=row.get("sampled_peak_tree_mib"),error=row.get("error")),f"{f}#{i+1}",tool=tool,project=proj,scope="project")
            for fname in ("source.json","review-words.json","transcript.json","review-segments.json","gpu-trial.json"):
                fp=f.parent/fname
                if fp.is_file():fact("project",fname,dict(local_ref=str(fp),sha256=digest(fp)),fp,scope="project",project=proj)
        native=MOTION/"knot-native.json"
        if native.exists():
            n=read(native);fact("error","native HyperFrames doctor timeout",dict(result=n["success"],message=n["error"],tags="hyperframes custom runtime"),native,tool="native-hyperframes")
        for f in sorted(MOTION.glob("full-content-edit/*/quality.json")):
            q=read(f)
            fact("tool","full-content QC "+f.parent.name,dict(checks=q["checks"],duration=q["output_duration"],tags="full-content ffmpeg captions"),f,tool="ffmpeg")
        for f in sorted((HOME/"benchmarks").glob("*/results.json")):
            for i,row in enumerate(read(f)):
                tool=row["engine"]
                payload={k:v for k,v in row.items() if k!="file"}
                payload.update(workload="1s custom Canvas",pin=tools[tool]["pin"],machine=machine(),tags="custom benchmark")
                fact("tool","equal-work benchmark",payload,f"{f}#{i+1}",tool=tool)
        for f in (HOME/"regression.json",HOME/"negative-tests.json",HOME/"recovery.json",HOME/"photo-test.json"):
            if f.exists():
                data=read(f)
                for key,val in data.items():
                    if key in ("file","folder","attempts"):continue
                    fact("error" if key in ("cublas_lookup","headroom_rejection","timeout_termination","dark_intro") else "tool",
                         key,dict(result=val,tags="hardware runtime fallback resource validation"),str(f)+"#"+key)
        for f in [PROJECT/"docs/GUIDE.md",PROJECT/"docs/GUIDE.md",PROJECT/"docs/LEARNINGS.md"]:
            for line in f.read_text(encoding="utf-8-sig").splitlines():
                if len(line)>40 and any(k in line.lower() for k in ("bundl","fonts.ts","motion-math","timeline.track","hinglish","cublas","transliteration")):
                    h=hashlib.sha256(line.encode()).hexdigest()[:16]
                    store.insert(record("tool","reported integration observation",dict(observation=line,tags="Hindi Hinglish fonts bundling Motionsmith runtime"),str(f)+"#"+h,source="reported",approval="observed"))
        for f in sorted((HOME/"jobs").glob("*/direction.json")):
            meta=f.parent/"memory-context.json"
            if meta.exists():
                bound=read(meta)
                if bound.get("space")!=store.folder.name:continue
                ingest_job(store,f.parent,tools,bound["scope"]["brand"],bound["scope"]["project"])
            else:ingest_job(store,f.parent,tools)
        for row in (read(MOTION/"template-catalog.json") if (MOTION/"template-catalog.json").is_file() else []):
            if row["verified"]:
                fact("creative",row["id"],dict(origin=row["source"],renderer="remotion",parameters=row["parameters"],license=row["license"],tags=row["style"],render_verified=True,human_approval=None),
                     str(MOTION/"template-catalog.json")+"#"+row["id"])
        for row in read(PROJECT/"config/template-evidence.json"):
            fact("creative",row["component"],dict(row,tags="ranking template educational",human_approval=None),str(PROJECT/"config/template-evidence.json")+"#"+row["component"])
    return store.db.total_changes-before

def ingest_job(store,folder,tools=None,brand="",project=None):
    tools=tools or registry()
    plan=read(folder/"direction.json");proj=project or plan["source_sha256"]
    tags=dict(scope="project",project=proj,brand=brand)
    def add(cat,key,payload,ref,**extra):
        r=record(cat,key,payload,str(ref),source="observed",approval="observed",**(tags|extra))
        store.observe(r)
    for fn in ("direction.json","routes.json","preview-qc.json","final-qc.json","caption-map.json","timeline.json","native-result.json"):
        f=folder/fn
        if f.is_file():
            sha=digest(f)
            add("project",fn,dict(local_ref=str(f),sha256=sha,revision=folder.name,source_sha256=plan["source_sha256"],tags=plan["style"]),str(f)+"#"+sha)
            if fn.endswith("-qc.json"):
                q=read(f)
                failed=[k for k,v in q["checks"].items() if not v]
                if failed:
                    add("error","delivery quality inspection",dict(failed_checks=failed,stage=fn,tags="captions quality inspection "+plan["style"]),str(f)+"#"+sha)
    if not (folder/"routes.json").is_file():return
    scenes={s["id"]:s for s in plan["scenes"]}
    for route in read(folder/"routes.json"):
        s=scenes[route["scene"]]
        for a in route["attempts"]:
            tool=a["tool"];m=a.get("metrics",{})
            if m.get("cached"):continue
            ref=str(folder/"routes.json")+"#"+s["id"]+"/"+tool
            c=conditions(s,tool,tools[tool]["pin"])
            payload=dict(conditions=c,success=a["success"],error=a.get("error"),recovered_by=route["actual"],tags=s["techniques"],**m)
            payload["cost_usd"]=tools[tool]["cost_usd"]
            if not a["success"]:
                payload.update(signature=hashlib.sha256(dump([tool,c["pin"],a.get("error")]).encode()).hexdigest(),root_cause=None,prevention=None)
            if a.get("error")=="motion requires at least two frames":payload["permanent_input_error"]=True
            add("tool" if a["success"] else "error",tool+" "+s["visual"],payload,ref,tool=tool)
            if a["success"]:
                path=Path(a["file"]).resolve()
                if not path.is_relative_to(BASE.resolve()):continue
                add("creative",s["id"],dict(renderer=tool,origin="studio render",preview=str(path),sha256=m["sha256"],duration=s["end"]-s["start"],parameters=s.get("props",{}),design=s.get("composition"),template=route.get("verified_template"),source_sha256=plan["source_sha256"],tags=s["techniques"],render_verified=m.get("decoded"),human_approval=None,license="project-scoped source"),ref)


