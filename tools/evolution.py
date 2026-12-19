"""Bounded proposal analysis, reviewed candidate recipes, testing and activation."""
import copy
import json
import os
from pathlib import Path
import statistics
import sys
import time
import uuid
import psutil
from jsonschema import validate
from evolution_store import Evolution,package_files
from evolution_assets import build_skill,build_template,test_skill,test_template,composition,POLICY
from evolution_repository import inspect_repo,test_repo
from route_engine import PROJECT,ROOT,HOME,read,save,render_asset,digest
from route_policy import registry
from studio_memory import Store,utc,dump

def find_patterns(e,store,scope=None):
    cfg=read(PROJECT/"config/improvement-policy.json")
    rows=store.db.execute("SELECT id,body FROM (SELECT id,body,active FROM memories ORDER BY rowid DESC LIMIT ?) WHERE active=1",(min(500,max(0,cfg["scan_records"])),))
    cap=max(0,min(4,cfg["proposals_per_job"]))
    if not cap:return []
    groups={};signals={}
    for row in rows:
        r=json.loads(row["body"]);data=r["payload"]
        if scope and any(r[k] and r[k]!=scope.get(k,"") for k in ("brand","project")):continue
        if r["category"]=="error" and data.get("error")=="motion requires at least two frames":
            key=(r["brand"],r["project"]);groups.setdefault(key,[]).append((row["id"],r["evidence"]))
            continue
        label=None
        if r["category"]=="error":label="repeated "+(data.get("signature") or r["key"])
        elif r["category"]=="preference" and r["approval"]=="approved":label="repeated feedback "+r["key"]
        elif r["category"]=="creative" and r["approval"]=="approved":label="approved reusable design"
        elif r["category"]=="tool" and data.get("success") and data.get("elapsed_s",0)>60:label="slow "+r["key"]
        elif r["category"]=="project" and "correct" in r["key"].lower():label="repeated manual correction"
        if label:
            key=(r["brand"],r["project"],r["tool"],label)
            signals.setdefault(key,[]).append((row["id"],r["evidence"].split("#")[0]))
    out=[]
    for (brand,project),items in groups.items():
        jobs=sorted({ref.split("#")[0] for _,ref in items})
        if len(jobs)<max(2,cfg["minimum_independent_jobs"]):continue
        out.append(e.propose("rule","Avoid dispatch for a motion shorter than the adapter minimum.",[i for i,_ in items],jobs,"motion-minimum",
                            dict(brand=brand,project=project,min_frames=2,benefit="Avoid two predictable rejected calls while preserving original footage.")))
        if len(out)>=cap:return out
    for (brand,project,tool,label),items in signals.items():
        refs=sorted({ref for _,ref in items})
        if len(refs)<max(2,cfg["minimum_independent_jobs"]):continue
        out.append(e.propose("workflow","Investigate "+label,[i for i,_ in items],refs,"review-"+__import__("hashlib").sha256(label.encode()).hexdigest()[:12],
                             dict(brand=brand,project=project,tool=tool,requires_design=True)))
        if len(out)>=cap:break
    return out
def analyze(e,scope=None,job=None):
    cfg=read(PROJECT/"config/improvement-policy.json")
    if job and (not cfg["post_job"] or e.db.execute("SELECT 1 FROM monitors WHERE job=?",(job,)).fetchone()):return []
    st=Store(e.space)
    try:proposals=find_patterns(e,st,scope)
    finally:st.db.close()
    if job:
        folder=HOME/"jobs"/job
        qc=read(folder/"final-qc.json");routes=read(folder/"routes.json")
        receipt=read(folder/"final-receipt.json")
        summary=dict(proposals=[p["id"] for p in proposals],active=[r[0] for r in e.db.execute("SELECT proposal FROM active")],
                     passed=all(qc["checks"].values()),recovered_scenes=sum(bool(r["recovery"]) for r in routes),
                     final_hash=receipt["sha256"],export_metrics=receipt.get("metrics"),evidence=str(folder/"events.jsonl"))
        with e.tx():e.db.execute("INSERT OR IGNORE INTO monitors VALUES(?,?,?)",(job,utc(),dump(summary)))
    return proposals
def filter_rule(rule,scene,decision,pins):
    dec=copy.deepcopy(decision)
    if "operation" in rule:
        from advanced_visual import IDS
        op=rule["operation"]
        if (scene.get("advanced",{}).get("operation")!=op or
                rule["adapter_sha"]!=digest(PROJECT/"tools/advanced_visual.py") or
                rule["runtime_lock"]!=digest(PROJECT/"docs/phase7-runtime.lock") or
                rule["pins"].get(IDS[op])!=pins.get(IDS[op])):return dec
        kept=[c for c in dec["candidates"] if c["tool"]!=IDS[op]]
        if not kept:raise ValueError("missing fallback")
        dec["rejected"][IDS[op]]="reviewed operation disabled"
        dec.update(candidates=kept,chosen=kept[0]["tool"])
        return dec
    if rule.get("runtime_lock")!=digest(PROJECT/"docs/phase3-package-lock.json") or rule.get("engine_sha")!=digest(PROJECT/"tools/route_engine.py"):return dec
    if round((scene["end"]-scene["start"])*30)>=rule["min_frames"]:return dec
    kept=[]
    for c in dec["candidates"]:
        t=c["tool"]
        if t in rule["pins"] and rule["pins"][t]==pins.get(t):
            dec["rejected"][t]="approved minimum-duration check"
        else:kept.append(c)
    if not kept:raise ValueError("rule removed every fallback")
    dec.update(candidates=kept,chosen=kept[0]["tool"])
    return dec
def active_routes(e,plan,decisions,scope):
    if not e.db.execute("SELECT 1 FROM active LIMIT 1").fetchone():return
    pins={k:t["pin"] for k,t in registry().items()}
    for s in plan["scenes"]:
        dec=decisions[s["id"]]
        for p,d in e.installed("rule",scope["brand"],scope["project"]):
            dec=filter_rule(read(d/"rule.json"),s,dec,pins)
        dec["skills"]+=discover(e," ".join([s["topic"],s["intent"],*s["techniques"]]),scope)
        decisions[s["id"]]=dec
def discover(e,query,scope=None):
    scope=scope or {};out=[]
    import re
    words=set(re.findall(r"\w+",query.lower()))
    for p,d in e.installed("skill",scope.get("brand",""),scope.get("project","")):
        skill=read(d/"skill.json")
        if words.intersection(skill["terms"]):out.append(dict(id=skill["name"],path=str(d/skill["entry"]),proposal=p["id"]))
    return out
def develop(e,id,network=False):
    p=e.get(id)
    if p["status"]!="Approved for development":raise ValueError("development approval required")
    if p["change"].get("requires_design"):raise ValueError("a directing agent must supply a concrete candidate design")
    folder=e.folder(id);folder.mkdir(parents=True,exist_ok=False)
    options=p["change"];kind=p["category"]
    try:
        if kind=="rule" and "disable_operation" in options:
            from advanced_visual import IDS
            op=options["disable_operation"]
            if op not in IDS:raise ValueError("unknown operation")
            save(folder/"rule.json",dict(operation=op,pins={IDS[op]:registry()[IDS[op]]["pin"]},
                 adapter_sha=digest(PROJECT/"tools/advanced_visual.py"),runtime_lock=digest(PROJECT/"docs/phase7-runtime.lock")))
        elif kind=="rule":
            pins={k:registry()[k]["pin"] for k in ("hyperframes","remotion")}
            save(folder/"rule.json",dict(min_frames=options.get("min_frames",2),pins=pins,fps=30,engine_sha=digest(PROJECT/"tools/route_engine.py"),runtime_lock=digest(PROJECT/"docs/phase3-package-lock.json"),scope={k:options.get(k,"") for k in ("brand","project")},provenance=p["memory_ids"],confidence="supported for tested inputs",version=id,approval="candidate"))
        elif kind=="skill":build_skill(folder)
        elif kind=="template":
            asset=None
            if options.get("asset"):
                st=Store(e.space)
                try:asset=st.get(options["asset"])
                finally:st.db.close()
                if any(asset[k]!=options.get(k,"") for k in ("brand","project")):raise ValueError("asset scope cannot be broadened")
            build_template(folder,asset)
        elif kind in ("repository","upgrade"):
            inspect_repo(folder,options["repository"],options["pin"],network)
            if kind=="upgrade":
                baseline=folder/"baseline"
                baseline.mkdir()
                original=options["upstream_diff"]["current"]
                inspect_repo(baseline,options["repository"],original,network)
        elif kind=="workflow":
            cfg=read(POLICY)
            # Only a tightening of a local resource ceiling can be activated by this recipe.
            ceiling=options.get("process_tree_mib")
            if type(ceiling)!=int or not 200<=ceiling<=cfg["process_tree_mib"]:raise ValueError("unsupported resource ceiling")
            save(folder/"workflow.json",dict(process_tree_mib=ceiling))
        elif kind=="feedback":
            from memory_context import direct
            st=Store(e.space)
            try:r=st.get(p["memory_ids"][0])
            finally:st.db.close()
            if r["category"]!="preference" or r["approval"]!="approved":raise ValueError("approved scoped feedback required")
            save(folder/"feedback.json",dict(key=r["key"],value=r["payload"]["value"],brand=r["brand"],project=r["project"],evidence=r["id"]))
        return e.transition(id,[p["status"]],"Implemented in isolation",{"package":str(folder)},files=package_files(folder))
    except Exception as exc:
        e.transition(id,[p["status"]],"Failed",{"development_error":str(exc)});raise
def rule_test(folder):
    rule=read(folder/"rule.json")
    if "operation" in rule:
        from advanced_visual import IDS,evidence
        op=rule["operation"];ident=IDS[op];qualified=evidence(op)
        if not qualified:raise ValueError("missing verified render")
        decision=dict(chosen=ident,candidates=[dict(tool=ident),dict(tool="original")],rejected={})
        blocked=filter_rule(rule,dict(advanced=dict(operation=op)),decision,rule["pins"])
        control=filter_rule(rule,{},decision,rule["pins"])
        return dict(passed=blocked["chosen"]=="original" and control==decision,
                    baseline=dict(chosen=ident),candidate=dict(chosen=blocked["chosen"],render_sha256=qualified["metrics"]["sha256"]))
    dec=dict(chosen="hyperframes",candidates=[dict(tool=t) for t in ("hyperframes","remotion","original")],rejected={})
    invalid=dict(start=0,end=1/30,visual="custom",composition=dict(background="#284451",layers=[]))
    reports=[]
    for apply in (False,True):
        start=time.perf_counter();rss=psutil.Process().memory_info().rss;attempts=0
        for _ in range(20):
            d=filter_rule(rule,invalid,dec,rule["pins"]) if apply else dec
            for c in d["candidates"]:
                if c["tool"]=="original":break
                try:render_asset(invalid,c["tool"],1080,1920,30,folder/"renders",read(POLICY))
                except ValueError as exc:
                    if str(exc)!="motion requires at least two frames":raise
                    attempts+=1
                else:raise ValueError("invalid input rendered")
        reports.append(dict(workload="20 identical one-frame requests",rejected_adapter_calls=attempts,elapsed_s=time.perf_counter()-start,
                            process_rss_mib=round(max(rss,psutil.Process().memory_info().rss)/2**20,2),actual="original",completed=20))
    control=filter_rule(rule,dict(invalid,end=2/30),dec,rule["pins"])
    ok=reports[0]["rejected_adapter_calls"]==40 and reports[1]["rejected_adapter_calls"]==0 and control["chosen"]=="hyperframes"
    return dict(passed=ok,baseline=reports[0],candidate=dict(reports[1],two_frame_control=control["chosen"]))
def test(e,id):
    p=e.transition(id,["Implemented in isolation"],"Testing");folder=e.folder(id)
    try:
        if package_files(folder)!=p["files"]:raise ValueError("candidate changed after development")
        kind=p["category"]
        if kind=="rule":r=rule_test(folder)
        elif kind=="template":r=test_template(folder)
        elif kind=="skill":r=test_skill(folder)
        elif kind in ("repository","upgrade"):
            r=test_repo(folder)
            if kind=="upgrade":
                old=test_repo(folder/"baseline")["candidate"]
                r["baseline"]=old
                r["passed"]=old["registry_entry"]["operations"]==r["candidate"]["registry_entry"]["operations"]
                if "frames" in old["result"]:
                    r["passed"]=r["passed"] and old["result"]["frames"]==r["candidate"]["result"].get("frames")
        elif kind=="workflow":
            from route_engine import execute
            d=folder/"tests";d.mkdir(exist_ok=True)
            results=[]
            for cfg in (read(POLICY),read(POLICY)|read(folder/"workflow.json")):
                result=execute([sys.executable,"-I","-c","print(sum(range(100000)))"],d,d/"canary.log",cfg)
                if (d/"canary.log").read_text().strip()!="4999950000":raise ValueError("canary failed")
                results.append(result)
            r=dict(baseline=results[0],candidate=results[1])
        else:
            from memory_context import direct
            f=read(folder/"feedback.json");plan=dict(script="devanagari",scenes=[dict(visual="custom")])
            revised=direct(plan,dict(rules={f["key"]:dict(value=f["value"])}))
            r=dict(baseline=plan,candidate=revised,passed=revised!=plan)
        if kind=="template" and r["candidate"]["distinct"]!=len(r["candidate"]["variations"]):
            r["passed"]=False
        if not r.get("passed",True):
            return e.transition(id,["Testing"],"Failed",{"regression":True},baseline=r["baseline"],candidate=r["candidate"])
        if package_files(folder)!=p["files"]:raise ValueError("package mutated during test")
        e.transition(id,["Testing"],"Passed",{},baseline=r["baseline"],candidate=r["candidate"])
        return e.transition(id,["Passed"],"Awaiting promotion approval")
    except Exception as exc:
        e.transition(id,["Testing"],"Failed",{"test_error":str(exc)});raise


