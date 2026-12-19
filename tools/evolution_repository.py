"""Read-only source review and allowlisted component evaluation."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from jsonschema import validate
from route_engine import PROJECT,MOTION,NODE,digest,read,save
from route_policy import registry

REPO="https://github.com/manuvegax/motionsmith"
PIN="831b461b2cd0c083a0c421d4a2b98f713857114d"
HASHES={"kinetic-type.js":"6aa6e16d742c41718d305cec57ad3dc9bde050d9d6b23f27cdeed9387fe2514e",
        "motion-math.js":"cb55dec8827537af93e702905bda7983c04da75d7c46747475747027e6ab010f"}
def reviewed_hashes(pin):
    if pin=="426e50ddffa2b1097306d93aa7bf72afc5daa3fd":
        return HASHES|{"motion-math.js":"a452bf88a30e1d161360cb1c1e06ec9c06ad238a437736d895cc6a95a2f60f16"}
    return HASHES

def slug(url):
    if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+",url) or url.endswith(("/.","/..")):raise ValueError("expected a GitHub repository URL")
    return url.split("github.com/")[1]
def api(url,suffix):
    req=Request("https://api.github.com/repos/"+slug(url)+suffix,headers={"User-Agent":"LocalStudio-source-review","Accept":"application/vnd.github+json"})
    with urlopen(req,timeout=18) as r:
        data=r.read(2_000_001)
    if len(data)>2_000_000:raise ValueError("source review response too large")
    return json.loads(data)
def upgrades(url,current=None):
    lock=current or next((x["commit"] for x in read(PROJECT/"versions.lock")["repositories"] if x["repository"]==url),None)
    if not lock:raise ValueError("update checks require an audited baseline")
    head=api(url,"/commits/HEAD")["sha"]
    try:release=api(url,"/releases/latest")
    except HTTPError as e:
        if e.code!=404:raise
        release={}
    comparison=api(url,"/compare/"+lock+"..."+head) if head!=lock else {}
    files=[r["filename"] for r in comparison.get("files",[])]
    changes=[dict(path=f["filename"],status=f["status"],patch=f.get("patch","")[:1200]) for f in comparison.get("files",[])[:12]]
    return dict(repository=url,current=lock,available=head,changed_files=files,source_diff=changes,commits_ahead=comparison.get("ahead_by",0),
                dependency_changes=[f for f in files if re.search("requirements|pyproject|lock|package.json",f)],release=release.get("tag_name"),release_notes=(release.get("body") or "")[:4500])
def inspect_repo(folder,url,pin,network=False):
    slug(url)
    if not re.fullmatch("[a-f0-9]{40}",pin):raise ValueError("exact commit required")
    local=MOTION/"upstream"/slug(url).split("/")[-1]
    def git(*args):
        return subprocess.check_output(["git","-c","safe.directory="+local.as_posix(),"-C",str(local),*args],stderr=subprocess.PIPE,timeout=25)
    local_ok=False
    if (local/".git").is_dir() and git("remote","get-url","origin").decode().strip().removesuffix(".git")==url:
        try:local_ok=git("rev-parse",pin+"^{commit}").decode().strip()==pin
        except subprocess.CalledProcessError:pass
    if local_ok:
        tree=git("ls-tree","-r","--name-only",pin).decode().splitlines()
        content=lambda fn:git("show",pin+":"+fn)
    elif network:
        if api(url,"/commits/"+pin)["sha"]!=pin:raise ValueError("unverified upstream commit")
        tree=[v["path"] for v in api(url,"/git/trees/"+pin+"?recursive=1")["tree"] if v["type"]=="blob"]
        def content(fn):return base64.b64decode(api(url,"/contents/"+fn+"?ref="+pin)["content"],validate=False)
    else:raise ValueError("local verified checkout unavailable; explicit network inspection required")
    def first(pattern):return next((f for f in tree if re.fullmatch(pattern,f,re.I)),None)
    readme,licensefile=first("README(?:\\.md|\\.rst)?"),first("LICEN[CS]E(?:\\.md|\\.txt)?")
    if not readme or not licensefile:raise ValueError("README and license are required")
    docs=content(readme)[:32000].decode(errors="replace");lic=content(licensefile)[:20000].decode(errors="replace")
    if not lic.strip():raise ValueError("empty license")
    (folder/"README-source.txt").write_text(docs,encoding="utf8");(folder/"LICENSE-source.txt").write_text(lic,encoding="utf8")
    if "THIRD_PARTY.md" in tree:(folder/"THIRD_PARTY.md").write_bytes(content("THIRD_PARTY.md"))
    manifests={}
    for f in ("pyproject.toml","requirements.txt","package.json","Cargo.toml"):
        if f in tree:manifests[f]=content(f)[:4000].decode(errors="replace")
    known=[k for k,v in registry().items() if v["repository"]==url]
    adapter="knowledge"
    if url==REPO and all("scripts/kit/"+fn in tree for fn in HASHES):
        for fn in reviewed_hashes(pin):
            body=content("scripts/kit/"+fn)
            path=folder/fn;path.write_bytes(body)
            if digest(path)!=reviewed_hashes(pin)[fn]:
                path.write_bytes(body.replace(b"\r\n",b"\n").replace(b"\n",b"\r\n"))
                if digest(path)!=reviewed_hashes(pin)[fn]:raise ValueError("component changed; review new source before execution")
        adapter="timed-word-state"
    save(folder/"repository.json",dict(repository=url,pin=pin,overlap=known,manifests=manifests,license=lic.splitlines()[0],adapter=adapter,
                    capabilities="timed word fill and state" if adapter!="knowledge" else "search approved source documentation",
                    hardware="CPU only",external_dependencies=[] if adapter=="knowledge" else ["existing pinned Node runtime"]))
def test_repo(folder):
    r=read(folder/"repository.json");start=time.perf_counter()
    if r["adapter"]=="timed-word-state":
        for fn,sha in reviewed_hashes(r["pin"]).items():
            if digest(folder/fn)!=sha:raise ValueError("component integrity check failed")
        js="const k=require('./kinetic-type.js');const words=[{text:'study',start:0,end:1},{text:'again',start:1,end:2}];console.log(JSON.stringify([0,.5,1.4,2].map(t=>k.karaoke(words,t))));"
        env={k:os.environ[k] for k in ("WINDIR","SYSTEMROOT") if k in os.environ}
        p=subprocess.run([str(NODE),"--permission","--allow-fs-read="+str(folder),"-e",js],cwd=folder,env=env,capture_output=True,check=True,timeout=10)
        rows=json.loads(p.stdout)
        if rows[1][0]["fill"]!=.5 or rows[2][1]["state"]!="active" or rows[-1][1]["state"]!="done":raise ValueError("word timing regression")
        result=dict(frames=rows,seconds=time.perf_counter()-start)
    else:
        text=(folder/"README-source.txt").read_text(encoding="utf8")
        terms=re.findall(r"\w{4,}",text.casefold())
        if not terms:raise ValueError("empty reference index")
        result=dict(query=terms[0],matches=terms.count(terms[0]))
    entry=dict(next(iter(registry().values())))
    entry.update(id="candidate-"+r["adapter"],repository=r["repository"],pin=r["pin"],state="knowledge" if r["adapter"]=="knowledge" else "verified",
                 operations=[r["adapter"]],verified=[r["adapter"]],input_schema={"type":"string"} if r["adapter"]=="knowledge" else {"type":"array"},output_schema={"type":"object"},runtime=r["external_dependencies"],hardware=r["hardware"],health="isolated test passed",license=r["license"],adapter=r["adapter"],timeout_s=10,retry_limit=0,fallback=[],measured_runtime_s=time.perf_counter()-start,limitations="Pinned reviewed module or read-only documentation only",formats=["json"],cost_usd=0,quality=None)
    validate({"version":1,"tools":[entry]},read(PROJECT/"config/registry.schema.json"))
    return dict(baseline=dict(native_caption_unit="cue",existing_repository_ids=r["overlap"]),candidate=dict(result=result,registry_entry=entry))


def invoke(folder,inputs):
    """Only reviewed, hash-bound code can consume synthetic or user-supplied JSON."""
    r=read(folder/"repository.json")
    if r["adapter"]=="knowledge":
        query=inputs["query"].casefold().strip()
        if not query:raise ValueError("empty reference query")
        return [line[:500] for line in (folder/"README-source.txt").read_text(encoding="utf8").splitlines() if query in line.casefold()][:8]
    words=inputs["words"];t=inputs["time"]
    if not isinstance(words,list) or len(words)>120 or type(t) not in (float,int) or not 0<=t<=86400:raise ValueError("invalid timed word request")
    for w in words:
        if set(w)!={"text","start","end"} or not isinstance(w["text"],str) or len(w["text"])>120 or not 0<=w["start"]<w["end"]<=86400:raise ValueError("invalid word timing")
    for fn,sha in reviewed_hashes(r["pin"]).items():
        if digest(folder/fn)!=sha:raise ValueError("reviewed module changed")
    js="const x=JSON.parse(process.argv[1]);console.log(JSON.stringify(require('./kinetic-type.js').karaoke(x.words,x.time)));"
    env={k:os.environ[k] for k in ("WINDIR","SYSTEMROOT") if k in os.environ}
    proc=subprocess.run([str(NODE),"--permission","--allow-fs-read="+str(folder),"-e",js,json.dumps(inputs)],env=env,cwd=folder,capture_output=True,timeout=10,check=True)
    return json.loads(proc.stdout)
