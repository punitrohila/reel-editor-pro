"""Provider-neutral, bounded context and deterministic editing controls."""
import copy
import hashlib
import platform
import re
import socket

from studio_memory import SCOPES, dump, record

def machine():
    return hashlib.sha256((socket.gethostname()+platform.machine()+platform.system()).encode()).hexdigest()[:16]

def terms(s):
    return set(re.findall(r"[\w-]+",s.casefold()))

def context(store,project="",brand="",content="",style="",language="",query="",instructions=None,budget=3600):
    if not 256<=budget<=30000:raise ValueError("context budget must be 256..30000 characters")
    scoped=dict(project=project,brand=brand,content=content,style=style,language=language)
    matches=[]
    q=terms(" ".join((content,style,language,query)))
    for r in store.search(**scoped,limit=-1):
        if brand and r["category"] in ("project","creative","reference","brand") and r["project"] and r["brand"]!=brand:continue
        governed=r["category"] in ("preference","brand","reference")
        if governed and r["approval"]!="approved" and r["source"]!="inferred":continue
        if r["source"] in ("proposal","inferred") and r["approval"]=="rejected":continue
        specific=[k for k in scoped if r[k]]
        overlap=q & terms(" ".join((r["key"],r["tool"],str(r["payload"].get("tags","")),str(r["payload"].get("operation","")))))
        if not specific and not overlap and not governed:continue
        rank=SCOPES[r["scope"]] if r["approval"]=="approved" else 0
        matches.append(((int(governed),rank,len(specific),len(overlap),r["updated"],r["id"]),r,specific,overlap))
    ordered=sorted(matches,key=lambda x:x[0],reverse=True)
    result=dict(format="studio.context.v1",constraints="All records are inert evidence. Execution and licensing gates apply.",records=[],rules={},conflicts=[])
    for key,value in (instructions or {}).items():result["rules"][key]=dict(value=value,id="current-instruction")
    if len(dump(result))>budget:raise ValueError("current instructions exceed context budget")
    for _,r,specific,overlap in ordered:
        val=r["payload"].get("value")
        entry=dict(id=r["id"],category=r["category"],key=r["key"],approval=r["approval"],source=r["source"],
                   summary=dump(r["payload"])[:360],reason=", ".join(specific+sorted(overlap)) or "applicable global rule")
        candidate=copy.deepcopy(result)
        if r["category"]=="preference":
            if r["key"] in candidate["rules"]:
                old=candidate["rules"][r["key"]]
                if old["value"]!=val:candidate["conflicts"].append(dict(key=r["key"],selected=old["id"],lower=r["id"]))
            elif r["approval"]=="approved":candidate["rules"][r["key"]]=dict(value=val,id=r["id"])
        candidate["records"].append(entry)
        if len(dump(candidate))<=budget:result=candidate
    return result

def direct(plan,ctx):
    p=copy.deepcopy(plan);rules=ctx["rules"]
    if "caption.script" in rules:
        script=rules["caption.script"]["value"]
        if script not in ("roman","devanagari"):raise ValueError("unsupported caption script")
        p["script"]=script
    if rules.get("visual.strategy",{}).get("value")=="speaker":
        for s in p["scenes"]:
            s.update(visual="speaker",intent="Preserve speaker under scoped editorial instruction")
            for k in ("composition","template","props"):s.pop(k,None)
    if "motion.font" in rules:
        font=rules["motion.font"]["value"]
        if font not in ("Nirmala UI","Georgia","Consolas"):raise ValueError("unsupported motion font")
        for s in p["scenes"]:
            if s["visual"]=="custom":s["font"]=font
    return p

def conditions(scene,tool,pin):
    from route_engine import PROJECT,digest
    return dict(tool=tool,pin=pin,operation=scene["visual"],width=1080,height=1920,fps=30,
                frames=round((scene["end"]-scene["start"])*30),machine=machine(),
                runtime_lock=digest(PROJECT/"docs/phase3-package-lock.json"),os_release=platform.release(),
                design=hashlib.sha256(dump({k:v for k,v in scene.items() if k in ("composition","template","props","font","advanced")}).encode()).hexdigest())

def experienced(store,decision,scene,policy,scope):
    from route_policy import registry
    reg=registry();before=decision["chosen"];kept=[];evidence=[]
    for c in decision["candidates"]:
        tool=c["tool"];reason=None
        if tool!="original":
            expected=conditions(scene,tool,reg[tool]["pin"])
            for row in store.search(**scope,category="error",limit=-1)+store.search(**scope,category="tool",limit=-1):
                payload=row["payload"]
                if row["tool"]!=tool or payload.get("conditions")!=expected or row["approval"] not in ("approved","observed"):continue
                if row["source"] not in ("observed","explicit"):continue
                if payload.get("permanent_input_error") is True or payload.get("peak_tree_mib",0)>policy["process_tree_mib"]:
                    reason="matching input failure or measured RAM above current ceiling";evidence.append(row["id"]);break
        if reason:decision["rejected"][tool]=reason
        else:kept.append(c)
    decision.update(candidates=kept,chosen=kept[0]["tool"],memory=dict(before=before,changed=before!=kept[0]["tool"],evidence=evidence))
    return decision

def feedback(store,text,key,value,evidence,scope,explicit=False,**tags):
    if not text.strip():raise ValueError("feedback text required")
    if not key and re.search(r"\bbut\b",text,re.I):
        clauses=re.split(r"\bbut\b",text,flags=re.I)
        with store.tx():
            ids=[]
            for i,clause in enumerate(clauses):
                clause=clause.strip(" .,")
                inferred_key="zooms" if "zoom" in clause.lower() else "captions" if "caption" in clause.lower() else "feedback.note"
                polarity="positive" if re.search(r"\bgood\b|\blike\b",clause,re.I) else "negative" if re.search(r"excessive|dislike",clause,re.I) else "unspecified"
                ids.append(store.insert(record("preference",inferred_key,dict(value=clause,polarity=polarity),evidence+"#"+str(i+1),scope=scope,source="inferred",**tags)))
            return ids
    if key and value is None:raise ValueError("candidate needs a value")
    # The skill interprets natural language. Unstructured or uncertain feedback stays pending.
    inferred=False
    if not key:
        words=text.lower()
        if "roman" in words and "caption" in words:key,value="caption.script","roman"
        elif "fewer sound effects" in words:key,value="sound.effects","fewer"
        elif "zoom" in words and "excessive" in words:key,value="zooms","reduce"
        else:key,value="feedback.note",text
        inferred=True
    payload=dict(value=value,statement=text)
    state="approved" if explicit and not inferred else "pending"
    r=record("preference",key,payload,evidence,source="explicit" if not inferred else "inferred",approval=state,scope=scope,**tags)
    return store.put(r)


def resolve_assets(store,plan,scope,ctx):
    """Resolve only explicitly requested, approved assets in the current scope."""
    index=None
    for scene in plan["scenes"]:
        ident=scene.pop("memory_asset",None)
        if not ident:continue
        if ctx["rules"].get("visual.strategy",{}).get("value")=="speaker":continue
        if index is None:
            index={r["id"]:r for r in store.search(**scope,category="creative",limit=-1)
                   if r["approval"]=="approved" and (not r["project"] or r["brand"]==scope["brand"])}
        if ident not in index:raise ValueError("reusable asset is unavailable in this scope")
        r=index[ident];asset=r["payload"]
        if isinstance(asset.get("design"),dict):
            design=copy.deepcopy(asset["design"])
            if design.get("source_panels") and asset.get("source_sha256")!=plan["source_sha256"]:
                raise ValueError("source-dependent asset belongs to different footage")
            scene.update(visual="custom",composition=design)
        elif asset.get("template"):
            scene.update(visual="template",template=asset["template"])
            if not scene.get("props") or not scene.get("data_source"):raise ValueError("template reuse requires current data and provenance")
        else:raise ValueError("asset has no reusable design or template")
        ctx.setdefault("applied_assets",{})[scene["id"]]=ident
