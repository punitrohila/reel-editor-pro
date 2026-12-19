"""PowerShell master skill operations for local improvement candidates."""
import argparse
import json
from evolution import *
from evolution_repository import REPO,PIN,slug,upgrades
from evolution_store import KINDS

def regression(e,id):
    from route_engine import digest
    import subprocess
    p=e.get(id)
    if p["status"]!="Awaiting promotion approval" or package_files(e.folder(id))!=p["files"]:raise ValueError("test candidate before regression qualification")
    d=e.folder(id)/"tests";d.mkdir(exist_ok=True)
    reports={}
    for script in ("test_evolution.py","test_studio_memory.py","memory_regression.py","route_recovery_test.py"):
        log=d/(script+".log")
        with log.open("w",encoding="utf8") as f:
            run=subprocess.run([sys.executable,"-B",PROJECT/"tools"/script],cwd=PROJECT,stdout=f,stderr=subprocess.STDOUT,timeout=1200)
        reports[script]=dict(exit=run.returncode,log_sha256=digest(log))
        if run.returncode:
            return e.transition(id,[p["status"]],"Failed",{"regression":reports})
    from evolution_store import hashed
    return e.transition(id,[p["status"]],p["status"],{"regression":reports},candidate=p["candidate"]|dict(regression=reports,qualified_files=hashed(p["files"])))

def analytics(e,brand):
    st=Store(e.space)
    try:items=st.search(brand=brand,category="performance",limit=200)
    finally:st.db.close()
    groups={}
    for r in items:
        d=r["payload"]
        if r["brand"]!=brand or r["source"]!="observed" and r["approval"]!="approved":continue
        key=(d["platform"],dump(d.get("editing_characteristics",{})))
        per_video=groups.setdefault(key,{})
        prior=per_video.get(d["video_id"])
        if not prior or d["measured_at"]>prior["measured_at"]:per_video[d["video_id"]]=d
    return [dict(platform=k[0],editing_characteristics=json.loads(k[1]),independent_videos=len(rows),
                 observations=[{m:v for m,v in d.items() if m in ("watch_time","engagement","retention_curve","views","measured_at")} for d in rows.values()],
                 sufficient_for_descriptive_comparison=len(rows)>=5,causation=None) for k,rows in groups.items()]

def main(argv):
    parser=argparse.ArgumentParser()
    parser.add_argument("group");parser.add_argument("action",nargs="?",default="status");parser.add_argument("id",nargs="?",default="")
    parser.add_argument("--space",default="studio");parser.add_argument("--category",choices=KINDS,default="workflow")
    parser.add_argument("--component");parser.add_argument("--problem");parser.add_argument("--memory-id",action="append",default=[])
    parser.add_argument("--evidence",action="append",default=[]);parser.add_argument("--options",default="{}")
    parser.add_argument("--approval");parser.add_argument("--stage",choices=["development","promotion"]);parser.add_argument("--network",action="store_true")
    parser.add_argument("--pin");parser.add_argument("--brand",default="");parser.add_argument("--project",default="");parser.add_argument("--asset")
    a=parser.parse_args(argv);e=Evolution(a.space);opts=json.loads(a.options)
    if not isinstance(opts,dict):raise ValueError("options must be a JSON object")
    g,cmd,id=a.group,a.action,a.id
    if g=="add-tool":
        repo=cmd;slug(repo)
        if not a.pin:
            a.pin=next((v["commit"] for v in read(PROJECT/"versions.lock")["repositories"] if v["repository"]==repo),None)
        if not a.pin:raise ValueError("provide the reviewed commit with --pin")
        result=e.propose("repository",a.problem or "Evaluate repository "+repo,a.memory_id,a.evidence or [repo],a.component or slug(repo).split("/")[-1].lower(),dict(opts,repository=repo,pin=a.pin))
    elif g=="upgrade" and cmd=="check":
        current=next((p["change"]["pin"] for p,_ in e.installed("upgrade") if p["change"]["repository"]==id),None)
        result=upgrades(id,current);save(e.root/("upstream-"+slug(id).replace("/","-")+".json"),result)
    elif g=="upgrade" and cmd=="propose":
        review=read(e.root/("upstream-"+slug(id).replace("/","-")+".json"))
        if review["available"]==review["current"]:raise ValueError("no changed upstream revision")
        result=e.propose("upgrade","Evaluate pinned upstream change",[],[id+"@"+review["available"]],a.component or slug(id).split("/")[-1].lower(),dict(repository=id,pin=review["available"],upstream_diff=review))
    elif (g,cmd) in (("template","learn"),("skill","create"),("improve","propose")):
        if not a.problem or not a.component:raise ValueError("provide --problem and --component")
        if a.asset:
            st=Store(e.space)
            try:r=st.get(a.asset)
            finally:st.db.close()
            if r["category"]!="creative" or r["approval"]!="approved":raise ValueError("approved asset required")
            opts.update(asset=a.asset,brand=r["brand"],project=r["project"]);a.memory_id.append(a.asset)
        result=e.propose({"template":"template","skill":"skill"}.get(g,a.category),a.problem,a.memory_id,a.evidence,a.component,opts)
    elif g=="improve" and cmd in ("status","list"):
        result=[dict(id=p["id"],component=p["component"],category=p["category"],status=p["status"]) for p in e.list()]
        if cmd=="status":result=dict(namespace=e.space,proposals=result,monitored_jobs=e.db.execute("SELECT count(*) FROM monitors").fetchone()[0])
    elif g=="improve" and cmd=="analyze":result=analyze(e)
    elif g=="improve" and cmd=="inspect":result=dict(proposal=e.get(id),ledger=[dict(r) for r in e.db.execute("SELECT * FROM ledger WHERE proposal=? ORDER BY seq",(id,))])
    elif g=="improve" and cmd=="analytics":result=analytics(e,a.brand)
    elif g=="improve" and cmd=="design":
        p=e.get(id);opts.update({k:p["change"][k] for k in ("brand","project") if k in p["change"]})
        result=e.transition(id,["Proposed"],"Proposed",{"design_revision":True},change=opts)
    elif g=="improve" and cmd=="approve":result=e.approve(id,a.stage,a.approval)
    elif g in ("improve","template","skill","upgrade") and cmd=="develop":result=develop(e,id,a.network)
    elif (g,cmd) in (("improve","test"),("upgrade","test"),("skill","validate"),("template","test")):result=test(e,id)
    elif g=="improve" and cmd=="regress":result=regression(e,id)
    elif g=="improve" and cmd=="compare":
        p=e.get(id);result=dict(status=p["status"],baseline=p["baseline"],candidate=p["candidate"])
    elif g=="improve" and cmd=="promote":result=e.promote(id)
    elif g=="improve" and cmd=="rollback":result=e.rollback(id,a.approval or "Operator requested rollback")
    elif g=="improve" and cmd=="reject":result=e.transition(id,["Proposed","Approved for development","Implemented in isolation","Failed","Awaiting promotion approval"],"Rejected",{"decision":a.approval or "Operator rejection"})
    elif g=="skill" and cmd=="discover":result=discover(e,id,dict(brand=a.brand,project=a.project))
    elif g=="tool" and cmd in ("list","use"):
        from evolution_repository import invoke
        installed=[(p,d) for k in ("repository","upgrade") for p,d in e.installed(k,a.brand,a.project)]
        if cmd=="list":result=[dict(proposal=p["id"],entry=p["candidate"]["registry_entry"]) for p,d in installed]
        else:
            item=next((d for p,d in installed if p["id"]==id),None)
            if item is None:raise ValueError("no approved active component in scope")
            result=invoke(item,opts)
    elif g=="template" and cmd=="use":
        item=next((d for p,d in e.installed("template",a.brand,a.project) if p["id"]==id),None)
        if item is None:raise ValueError("no approved active template in scope")
        result=composition(read(item/"template.json"),opts)
    else:raise ValueError("unsupported improvement operation")
    print(json.dumps(result,ensure_ascii=True,indent=2))

