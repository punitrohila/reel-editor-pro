"""Management interface for the PowerShell master skill launcher."""
import argparse
import json
from studio_memory import Store,record
from memory_context import context,feedback

def arguments(p):
    p.add_argument("--space",default="studio")
    for k in ("brand","project","content","style","language"):p.add_argument("--"+k,default="")
    p.add_argument("--scope",choices=["global","brand","content","project"],default="project")
    p.add_argument("--category",default="")
    p.add_argument("--key")
    p.add_argument("--value",help="Plain text, or JSON object for profiles and assets")
    p.add_argument("--evidence")
    p.add_argument("--approved",action="store_true")
    p.add_argument("--budget",type=int,default=3600)

def main(argv):
    p=argparse.ArgumentParser()
    p.add_argument("group",choices="memory learn brand reference feedback".split())
    p.add_argument("action",nargs="?",default="status")
    p.add_argument("argument",nargs="?",default="")
    arguments(p);a=p.parse_args(argv)
    s=Store(a.space)
    tags={k:getattr(a,k) for k in ("brand","project","content","language","style")}
    value=a.value
    if value and value.startswith("{"):value=json.loads(value)
    ev=a.evidence
    if a.group=="feedback":
        if not ev:raise ValueError("feedback requires an evidence reference")
        result=feedback(s,a.action,a.key,value,ev,a.scope,a.approved,**tags)
    elif a.group=="learn":
        if a.action not in ("history","status"):raise ValueError("use learn history")
        from memory_import import history
        result=dict(database_changes=history(s),active=s.counts())
    elif a.group=="memory" and a.action in ("status","context","search","errors","inspect","audit","export","backup","restore","import","forget"):
        if a.action=="status":result=dict(database=str(s.folder/"studio.sqlite3"),schema=2,active=s.counts())
        elif a.action=="context":result=context(s,**tags,query=a.argument,budget=a.budget)
        elif a.action=="search":result=s.search(**tags,query=a.argument,category=a.category)
        elif a.action=="errors":
            groups={}
            for r in s.search(**tags,query=a.argument,category="error",limit=-1):
                data=r["payload"];sig=data.get("signature",r["key"])
                group=groups.setdefault(sig,dict(signature=sig,tool=r["tool"],occurrences=0,evidence=[],recovery=[],root_cause=data.get("root_cause"),prevention=data.get("prevention")))
                group["occurrences"]+=1;group["evidence"].append(r["id"])
                if data.get("recovered_by"):group["recovery"].append(data["recovered_by"])
            result=list(groups.values())
        elif a.action=="inspect":result=s.get(a.argument)
        elif a.action=="audit":result=[dict(x) for x in s.db.execute("SELECT * FROM audit WHERE id=? ORDER BY seq",(a.argument,))]
        elif a.action=="forget":s.forget(a.argument);result="forgotten"
        elif a.action in ("backup","export"):result=s.snapshot(a.argument,a.action=="backup")
        else:s.load(a.argument,a.action=="restore");result="loaded"
    elif a.group=="brand" and a.action=="inspect":
        result=s.search(brand=a.argument or a.brand,category="brand")
    elif a.group=="reference" and a.action=="search":result=s.search(**tags,query=a.argument,category="reference")
    elif (a.group,a.action) in (("memory","add"),("brand","create"),("reference","save")):
        if not ev or value is None:raise ValueError("provide value and evidence")
        category={"brand":"brand","reference":"reference"}.get(a.group,a.category)
        if a.group=="brand":tags["brand"]=a.argument or a.brand;a.scope="brand"
        payload=value if isinstance(value,dict) else dict(value=value)
        result=s.put(record(category,a.key or a.argument or category,payload,ev,scope=a.scope,approval="approved" if a.approved else "pending",**tags))
    elif (a.group=="memory" and a.action in ("approve","reject","update")) or (a.group=="brand" and a.action=="update"):
        if not ev:raise ValueError("revision evidence required")
        if a.group=="brand" and s.get(a.argument)["category"]!="brand":raise ValueError("expected a brand profile ID")
        changes={"source":"explicit"}
        if a.action=="update":
            if value is None:raise ValueError("provide updated value")
            changes["payload"]=value if isinstance(value,dict) else dict(value=value)
        else:changes["approval"]="approved" if a.action=="approve" else "rejected"
        result=s.revise(a.argument,changes,ev)
    else:raise ValueError("unsupported memory operation")
    print(json.dumps(result,ensure_ascii=True,indent=2))

