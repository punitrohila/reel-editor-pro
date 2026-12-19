"""Command surface used by the project reel-editor-pro skill."""
import argparse
import sys
from pathlib import Path

from route_engine import HOME,PROJECT,ROOT,digest,read,save,slot
from route_job import validate_plan,workflow
from route_policy import CFG,catalog,health,registry,routes,skills
from studio import analyze

def preserve(job):
    source=read(job/"source.json")
    f=job/"review-words.json"
    if not f.exists():f=job/"words.json"
    words=read(f); cues=[];group=[]
    for i,w in enumerate(words):
        group.append(w)
        if len(group)>=6 or i==len(words)-1 or w["word"].rstrip().endswith((".","?","।","!")):
            text=" ".join(x["word"].strip() for x in group)
            if group[-1]["end"]>group[0]["start"]:
                cues.append(dict(words=[group[0]["id"],group[-1]["id"]],devanagari=text,roman=text))
                group=[]
    if group and cues:
        cues[-1]["words"][1]=group[-1]["id"]
        for k in ("devanagari","roman"):cues[-1][k]+=" "+" ".join(x["word"].strip() for x in group)
    duration=min(float(s.get("duration",source["probe"]["format"]["duration"])) for s in source["probe"]["streams"] if s["codec_type"]=="video")
    return dict(version=1,source_sha256=source["sha256"],words_sha256=digest(f),mode="full-content-edit",
        planning="unattended-preserve",audience="Unspecified",category="Unclassified",style="minimal",
        narrative="Literal transcription. Semantic review outstanding.",script="devanagari",
        keep=[dict(start=0,end=duration,reason="Preserve original delivery")],captions=cues,
        scenes=[dict(id="source",start=0,end=duration,visual="speaker",intent="Preserve source without semantic inference",
                    topic="unclassified",techniques=["speaker"])])

def main():
    if sys.argv[1:] == ['doctor']:
        from beta_health import doctor
        return doctor()
    if sys.argv[1:2] == ['production']:
        from production import main as produce
        return produce(sys.argv[2:])
    if sys.argv[1:2] == ['advanced']:
        from advanced_review import main as advanced
        return advanced(sys.argv[2:])
    if sys.argv[1:2] == ['voiceover']:
        from voiceover import main as voiceover_main
        raise SystemExit(voiceover_main(sys.argv[2:]))
    if sys.argv[1:2] and sys.argv[1] in ("improve","template","skill","add-tool","upgrade","tool"):
        from evolution_cli import main as improve
        return improve(sys.argv[1:])
    if sys.argv[1:2] and sys.argv[1] in ("memory","brand","reference","learn","feedback"):
        from memory_cli import main as manage
        return manage(sys.argv[1:])
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("health")
    for name in ("skills","templates"):sub.add_parser(name).add_argument("query")
    p=sub.add_parser("prepare");p.add_argument("source",type=Path);p.add_argument("job",type=Path)
    p.add_argument("--language",default="hi");p.add_argument("--phrase-boundaries",type=float,nargs="+")
    for name in ("run","explain","auto","plan"):
        p=sub.add_parser(name);p.add_argument("job",type=Path)
        if name!="auto":p.add_argument("plan",type=Path)
        for flag in ("brand","language","project"):p.add_argument("--"+flag,default="")
        p.add_argument("--space",default="studio")
        p.add_argument("--instruction",action="append",default=[],help="Current explicit key=value override")
        p.add_argument("--budget",type=int,default=3600)
        p.add_argument("--evaluate-template",action="store_true")
        p.add_argument("--usage",choices=["evaluation","commercial"],default="commercial")
    sub.add_parser("benchmark")
    args=parser.parse_args();policy=read(CFG/"routing-policy.json")
    if args.cmd=="prepare":
        import tempfile
        from copy import copy
        job=args.job.resolve()
        request=dict(source_sha256=digest(args.source),language=args.language,phrase_boundaries=args.phrase_boundaries)
        if job.exists():
            if not (job/"prepare-request.json").is_file() or read(job/"prepare-request.json")!=request:
                parser.error("existing job has a different preparation request; supply a new job folder")
            validate_plan(job,read(job/"preserve.json"))
        else:
            job.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=job.parent,prefix="studio-prep-") as temp:
                work=copy(args);work.job=Path(temp)/"job"
                with slot(policy):analyze(work)
                save(work.job/"preserve.json",preserve(work.job))
                save(work.job/"prepare-request.json",request)
                work.job.rename(job)
        print(job)
    elif args.cmd=="health":
        import json
        print(json.dumps({k:dict(state=t["state"],operation_health=health(t)) for k,t in registry().items()},indent=2))
    elif args.cmd=="skills":
        import json
        print(json.dumps(skills(args.query),indent=2))
    elif args.cmd=="templates":
        for t in catalog(args.query)[:20]:print(t["id"],"verified" if t["verified"] else "indexed",t["category"])
    elif args.cmd=="benchmark":
        from route_benchmark import run_benchmark
        run_benchmark()
    else:
        plan=preserve(args.job) if args.cmd=="auto" else read(args.plan)
        validate_plan(args.job,plan)
        memory=dict(space=args.space,brand=args.brand,language=args.language,project=args.project,budget=args.budget,instructions=dict(v.split("=",1) for v in args.instruction))
        if args.cmd in ("explain","plan"):
            import json
            from route_job import memory_plan
            st,scope,ctx,revised,dec=memory_plan(plan,policy,args.usage,args.evaluate_template,**memory)
            validate_plan(args.job,revised)
            print(json.dumps(dict(context=ctx,plan=revised,routes=dec),indent=2,ensure_ascii=True))
            st.db.close()
        else:workflow(args.job,plan,policy,args.usage,args.evaluate_template,**memory)

if __name__=="__main__":main()



