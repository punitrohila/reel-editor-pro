"""Discovery and eligibility checks for the studio's local adapters."""
import importlib.util
import json
import re
import shutil
import statistics
from pathlib import Path

from jsonschema import validate
from route_engine import BASELINE, CHROME, HOME, MOTION, NODE, PROJECT, RT, TEMPLATES, digest, read
from studio import MODEL, UPSTREAM

CFG=PROJECT/"config"
UP=MOTION/"upstream"
SKILLS={
 "broll":("b-roll-skills/skills/talking-head-b-roll/SKILL.md","speaker dialogue overlay documentary interview podcast broll"),
 "motion":("motionsmith/SKILL.md","typography kinetic metaphor custom editorial motion parallax transition collage"),
 "diagram":("explainer-video-skills/skills/diagram-animation/SKILL.md","diagram relationship comparison sequence graph flow infographic"),
 "isometric":("explainer-video-skills/skills/isometric-animation/SKILL.md","isometric dimensional architecture exploded spatial"),
 "whiteboard":("explainer-video-skills/skills/whiteboard-animation/SKILL.md","whiteboard handwriting marker sketch"),
 "explainer":("explainer-video-skills/skills/explainer-video/SKILL.md","explainer explanation educational tutorial"),
 "continuity":("hyperframes/.agents/skills/motion-doctrine/SKILL.md","cinematic camera transition editorial parallax layering"),
 "template":("opus-motion-library/.claude/skills/opus-motion/SKILL.md","template chart graph ranking"),
 "react":("skills/skills/remotion-best-practices/SKILL.md","react remotion template"),
}
def tokens(value):
    return set(re.findall(r"[\w-]+",value.lower()))


def skills(text):
    q=tokens(text.replace("-"," "))
    ranks=sorted(((len(q&tokens(tags)),k,path) for k,(path,tags) in SKILLS.items()),reverse=True)
    return [dict(id=k,path=str(UP/path)) for n,k,path in ranks if n and (UP/path).is_file()][:3]


def catalog(query):
    rows=(read(MOTION/"template-catalog.json") if (MOTION/"template-catalog.json").is_file() else [])
    for t in rows:
        if t["id"] not in BASELINE and qualified(t["id"]):t["verified"]=True
    q=tokens(query)
    def match(t):
        return len(q & tokens(" ".join([t["id"].replace("-"," "),t["category"],t["purpose"],*t["style"]])))
    return sorted((t for t in rows if match(t)),key=lambda t:(-match(t),not t["verified"],t["id"]))


def qualified(ident):
    if ident not in TEMPLATES:return False
    for e in read(CFG/"template-evidence.json"):
        if e["component"]==ident:
            src=UP/"opus-motion-library/src/motions"/TEMPLATES[ident][1]/(ident+".tsx")
            return src.is_file() and digest(src)==e["component_sha256"] and e["proof"]["decoded"]
    return False


def registry():
    data=read(CFG/"tool-registry.json")
    validate(data,read(CFG/"registry.schema.json"))
    return {t["id"]:t for t in data["tools"]}


def health(tool):
    if tool["state"]!="verified":return tool["health"]
    if tool.get("adapter")=="advanced_visual.asset":
        from advanced_visual import evidence
        from pathlib import Path
        files=read(CFG/"phase7-identities.json").get(tool["id"],{})
        for relative,expected in files.items():
            path=Path.home()/"AppData/Local"/relative
            if not path.is_file() or digest(path)!=expected:return "qualified runtime identity mismatch"
        if not files or not all(evidence(op) for op in tool["operations"]):return "missing decoded qualification"
    paths={"node":NODE,"chrome":CHROME,"hyperframes":RT/"node_modules/.bin/hyperframes.cmd",
           "remotion":RT/"node_modules/.bin/remotion.cmd","model.small":MODEL/"model.bin",
           "openmontage":UPSTREAM/"tools/video/video_compose.py"}
    for dep in tool["runtime"]:
        if dep in paths and not paths[dep].is_file():return "missing "+dep
        if dep in ("ffmpeg","ffprobe") and not shutil.which(dep):return "missing "+dep
        if dep=="ctranslate2" and not importlib.util.find_spec(dep):return "missing "+dep
    return "ready"


def template_problem(scene,allow_trial):
    ident=scene.get("template","")
    if ident not in TEMPLATES:return "template has no reviewed execution adapter"
    if ident not in BASELINE and not allow_trial and not qualified(ident):return "template requires explicit evaluation"
    if not scene.get("data_source"):return "template input provenance missing"
    rows=(read(MOTION/"template-catalog.json") if (MOTION/"template-catalog.json").is_file() else [])
    t=next((t for t in rows if t["id"]==ident),None)
    if not t:return "template not indexed"
    props=scene.get("props",{})
    if set(props)-set(t["parameters"]):return "unsupported template parameter"
    # Accept only reviewed inert scalar and numerical data parameters.
    if ident=="iso-bar-chart":
        vals=props.get("values",[])
        if not isinstance(vals,list) or not 2<=len(vals)<=32 or any(type(v) not in (int,float) or not 0<v<=10000 for v in vals):return "invalid chart values"
        if set(props)-{"values","showCharacter","accent","background","beatFrames"}:return "unreviewed chart parameter"
    elif ident=="node-network":
        if set(props)-{"title","count","seed","nodesLabel","linksLabel","potentialLabel"} or type(props.get("count")) is not int or not 20<=props["count"]<=140:return "invalid network parameters"
    else:
        names=props.get("names",[]);frames=props.get("frames",[])
        if not isinstance(names,list) or not all(isinstance(n,str) and n.strip() for n in names) or not isinstance(frames,list) or not 2<=len(names)<=12 or not 2<=len(frames)<=30:return "ranking needs named series and steps"
        if set(props)-{"names","frames","title","subtitle","background","topN","stepFrames"}:return "unreviewed ranking parameter"
        for f in frames:
            if not isinstance(f,dict) or set(f)!={"label","values"} or not isinstance(f["label"],str) or not isinstance(f["values"],list) or len(f["values"])!=len(names) or any(type(x) not in (int,float) or not 0<=x<=10000 for x in f["values"]):return "invalid ranking step"
    if "background" in props and not re.fullmatch(r"#[0-9a-fA-F]{6}",str(props["background"])):return "invalid background color"
    for k,v in props.items():
        default=t["parameters"][k].get("default")
        if default is not None and not isinstance(v,type(default)):return "wrong type for "+k
    if len(json.dumps(props))>12000 or re.search(r"(https?://|file:|data:|<script|javascript:)",json.dumps(props),re.I):return "unsafe or oversized template input"
    return None


def routes(scene,style,policy,usage,allow_trial=False):
    reg=registry()
    if "advanced" in scene:
        from advanced_visual import select
        basic=dict(scene,visual="speaker");basic.pop("advanced")
        from advanced_visual import IDS
        ident=IDS[scene["advanced"]["operation"]]
        if health(reg[ident])!="ready":reg[ident]=dict(reg[ident],state="unavailable")
        return select(scene,reg,policy,routes(basic,style,policy,usage,allow_trial))
    kind=scene["visual"]; candidates=[];rejected={}
    skill_query=" ".join([scene["intent"],scene["topic"],kind,style,*scene["techniques"]])
    selection=skills(skill_query)
    ranked=[]
    if kind=="template":
        ranked=[r["id"] for r in catalog(skill_query) if r["id"] in TEMPLATES]
        if not scene.get("template"):
            selected=next((i for i in ranked if not template_problem(dict(scene,template=i),allow_trial)),None)
            if selected:scene=dict(scene,template=selected)
    durations={}
    bench=HOME/"latest-benchmark.json"
    if bench.exists():
        for row in read(Path(read(bench)["path"])):
            if row["success"] and row["phase"]!="warmup":
                durations.setdefault(row["engine"],[]).append(row["elapsed_s"])
    for name in ("native-hyperframes","hyperframes","remotion","original"):
        t=reg[name];problem=None
        op="speaker" if name=="original" else ("template" if name=="remotion" and kind=="template" else "custom")
        if name=="original":pass
        elif name=="native-hyperframes":problem=t["health"]
        elif kind=="speaker":problem="director requested original footage"
        elif op not in t["operations"]:problem="operation outside verified adapter capabilities"
        elif op=="template":problem=template_problem(scene,allow_trial)
        elif not scene.get("composition"):problem="no authored visual specification"
        if not problem and health(t)!="ready":problem=health(t)
        if name=="remotion" and usage=="commercial" and not policy["commercial_remotion_eligible"]:problem="commercial license eligibility unconfirmed"
        if t["cost_usd"] is None or t["cost_usd"]>policy["budget_usd"]:problem=problem or "cost ineligible"
        if problem:rejected[name]=problem;continue
        # Editorial fit is a policy preference. No aesthetic quality observations exist.
        fit=1 if name==policy["preference"].get(kind) else .5
        if name=="original" and kind!="speaker":fit=0
        comparable=durations if kind=="custom" else {}
        secs=statistics.median(comparable[name]) if name in comparable else None
        speed=min(statistics.median(s) for s in comparable.values())/secs if secs else None
        scores=dict(quality=None,suitability=fit,speed=speed,cost=1)
        score=sum(policy["weights"][k]*v for k,v in scores.items() if v is not None)
        candidates.append(dict(tool=name,operation=op,scores=scores,score=round(score,4),benchmark_proxy_s=secs))
    candidates.sort(key=lambda c:(c["tool"]=="original" and kind!="speaker",-c["score"]))
    if not candidates:raise ValueError("No eligible local delivery path")
    return dict(scene=scene["id"],intent=scene["intent"],topic=scene["topic"],style=style,
                candidates=candidates,rejected=rejected,skills=selection,chosen=candidates[0]["tool"],
                template=scene.get("template"),template_matches=ranked,
                semantic_review="director brief",aesthetic_approval=None)


