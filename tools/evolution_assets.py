"""Studio-owned candidate builders. Candidate inputs are inert data."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from jsonschema import validate
from route_engine import PROJECT,ROOT,NODE,read,save,digest,render_asset,execute
from evolution_layout import fit

CREATOR=Path.home()/".codex/skills/.system/skill-creator/scripts"
POLICY=PROJECT/"config/routing-policy.json"
COLOR={"type":"string","pattern":"^#[0-9a-fA-F]{6}$"}
def object_schema(props):
    return dict(type="object",properties=props,required=list(props),additionalProperties=False)
TEXT={"type":"string","minLength":1,"maxLength":90}
BARS=object_schema(dict(title=TEXT,labels=dict(type="array",minItems=2,maxItems=4,items=TEXT),
                       values=dict(type="array",minItems=2,maxItems=4,items=dict(type="number",exclusiveMinimum=0,maximum=10000)),
                       accent=COLOR,seconds=dict(type="number",minimum=1,maximum=4)))
EXAMPLES=[
    dict(title="Water use",labels=["Kitchen","Garden"],values=[30,70],accent="#82DBBE",seconds=1.4),
    dict(title="अभ्यास का समय",labels=["पढ़ना","लिखना","दोहराना"],values=[25,15,10],accent="#FFD083",seconds=1.7),
    dict(title="Weekly sessions",labels=["Mon","Tue","Thu","Sat"],values=[2,4,3,1],accent="#B9C7FF",seconds=2.0)]
def contrast(hexcolor):
    def lum(h):
        a=[int(h[i:i+2],16)/255 for i in (1,3,5)]
        return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),a))
    return (lum(hexcolor)+.05)/(lum("#243644")+.05)
def composition(spec,params):
    validate(params,spec["input_schema"])
    if spec["kind"]=="approved-vector":
        scene=copy.deepcopy(spec["scene"])
        for i,layer in enumerate(scene["composition"]["layers"]):
            if layer["kind"]=="text":
                layer["text"]=params["text"+str(i)]
                layer["size"]=fit(layer["text"],int(min(500-layer["x"],layer.get("w",460))),int(layer.get("size",32)))["size"]
        return scene
    title,labels,values,accent,seconds=(params[k] for k in ("title","labels","values","accent","seconds"))
    if len(labels)!=len(values) or contrast(accent)<3:raise ValueError("values/labels mismatch or insufficient bar contrast")
    def text(v,x,y,size,start=0,width=448):
        return dict(kind="text",text=v,x=x,y=y,size=fit(v,width,size)["size"],w=width,color="#FFFFFF",start=start,enter=.25)
    layers=[text(title,46,220,48)]
    for i,(label,value) in enumerate(zip(labels,values)):
        y=315+i*104;delay=.07*i
        layers.extend([text(label,46,y,32,delay,315),text(str(value),390,y,28,delay,102),
            dict(kind="rect",x=46,y=y+18,w=round(448*value/max(values),2),h=20,color=accent,start=delay,enter=seconds*.55)])
    return dict(id="comparison",start=0,end=seconds,visual="custom",topic=title,intent="compare supplied values",
                techniques=["animated comparison"],composition=dict(background="#243644",layers=layers))
def build_template(folder,asset=None):
    if asset:
        if asset["approval"]!="approved" or not asset["active"] or asset["category"]!="creative":raise ValueError("approved creative record required")
        design=asset["payload"].get("design")
        if not design or design.get("source_panels"):raise ValueError("this adapter needs a source-independent vector design")
        layers=design["layers"];fields={"text"+str(i):TEXT for i,l in enumerate(layers) if l["kind"]=="text"}
        if not fields:raise ValueError("no editable text slots")
        scene=dict(id="learned",start=0,end=asset["payload"]["duration"],visual="custom",composition=design,topic="approved design",intent="reuse approved design",techniques=["typography"])
        spec=dict(kind="approved-vector",input_schema=object_schema(fields),scene=scene,origin=asset["id"],license=asset["payload"].get("license","scope restricted"),brand=asset["brand"],project=asset["project"])
        samples=[{k:v for k in fields} for v in ("Focus","अभ्यास","Review")]
    else:
        spec=dict(kind="comparison-bars",input_schema=BARS,origin="studio-authored numerical comparison",license="studio authored",brand="",project="")
        samples=EXAMPLES
    spec["output_schema"]=read(PROJECT/"config/scene-requirements.schema.json")["properties"]["scenes"]["items"]
    save(folder/"template.json",spec);save(folder/"variations.json",samples)
def test_template(folder):
    spec=read(folder/"template.json");rows=[]
    for params in read(folder/"variations.json"):
        scene=composition(spec,params);validate(scene,spec["output_schema"])
        path,m=render_asset(scene,"hyperframes",1080,1920,30,folder/"renders",read(POLICY))
        rows.append(dict(parameters=params,preview=str(path),metrics=m))
    if spec["kind"]=="comparison-bars":
        for bad in (dict(EXAMPLES[0],title="W"*90),dict(EXAMPLES[0],accent="#243644"),dict(EXAMPLES[0],seconds=.01)):
            try:composition(spec,bad)
            except (ValueError,__import__("jsonschema").ValidationError):continue
            raise ValueError("invalid layout or timing passed")
    return dict(baseline={"type":"fixed composition","editable_datasets":0},candidate=dict(variations=rows,distinct=len({r["metrics"]["sha256"] for r in rows}),human_approval=None))

def build_skill(folder):
    parent=folder/"skills";parent.mkdir()
    subprocess.run([sys.executable,"-B",str(CREATOR/"init_skill.py"),"portrait-label-fit","--path",str(parent),"--resources","scripts","--interface","short_description=Check portrait graphic labels for phone readability"],check=True,capture_output=True,timeout=30)
    d=parent/"portrait-label-fit"
    shutil.copyfile(PROJECT/"tools/evolution_layout.py",d/"scripts/fit.py")
    (d/"SKILL.md").write_text("---\nname: portrait-label-fit\ndescription: Measure title and chart label widths for portrait graphics before rendering, including Devanagari labels.\n---\n\nRun scripts/fit.py TEXT --width WIDTH with the studio interpreter. Width uses the 540-unit portrait design grid. Use the returned font size. If the label cannot fit above the minimum size, shorten the wording with editorial review. Keep the source wording and evidence in the edit plan. See the master skill for media and approval scope.\n",encoding="utf8")
    save(folder/"skill.json",dict(name="portrait-label-fit",terms=["overflow","label","labels","readability","typography"],entry="skills/portrait-label-fit/SKILL.md",operation="measure-label",dependencies=["Pillow","Nirmala UI"]))
def test_skill(folder):
    d=folder/"skills/portrait-label-fit"
    subprocess.run([sys.executable,"-B",str(CREATOR/"quick_validate.py"),str(d)],check=True,capture_output=True,timeout=30)
    script=d/"scripts/fit.py"
    if digest(script)!=digest(PROJECT/"tools/evolution_layout.py"):raise ValueError("skill helper differs from reviewed implementation")
    results=[]
    for label,width in (("Weekly results",420),("अभ्यास",160),("W"*90,50)):
        p=subprocess.run([sys.executable,"-B",str(script),label,"--width",str(width)],capture_output=True,timeout=15)
        if bool(p.returncode)!=(width==50):raise ValueError("unexpected label validation")
        results.append(json.loads(p.stdout) if not p.returncode else {"rejected_overflow":True})
    return dict(baseline=dict(specialized_measurement=False),candidate=dict(actual_invocations=results,metadata_valid=True))

