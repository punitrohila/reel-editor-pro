"""Report local beta readiness without creating a replacement memory database."""
import json
from importlib.metadata import distributions
import shutil
import sqlite3
import subprocess
import sys
import psutil
from route_engine import PROJECT, ROOT, NODE, read
from route_policy import registry,health
from studio import MODEL

def doctor():
    report={"python":sys.version,"project":str(PROJECT),"studio":str(ROOT),
            "free_GiB":round(shutil.disk_usage(ROOT).free/2**30,2),
            "available_MiB":psutil.virtual_memory().available//2**20,
            "policy":read(PROJECT/"config/routing-policy.json")}
    for name,exe in (("node",NODE),("ffmpeg",shutil.which("ffmpeg")),("ffprobe",shutil.which("ffprobe"))):
        try:
            version=subprocess.check_output([str(exe),"--version" if name=="node" else "-version"],timeout=10,text=True).splitlines()[0]
            report[name]=[str(exe),version]
        except (OSError,subprocess.SubprocessError,IndexError) as exc:report[name]=str(exc)
    report["model"]={f:(MODEL/f).is_file() for f in ("model.bin","tokenizer.json","config.json")}
    report["pins"]=len(read(PROJECT/"versions.lock")["repositories"])
    report["python_path"]=sys.executable
    report["runtime_pins"]={}
    for lock,base in (("phase2-requirements.lock",ROOT),("phase7-runtime.lock",ROOT/"advanced")):
        site=base/"venv/Lib/site-packages"
        installed={d.name.lower().replace("_","-"):d.version for d in distributions(path=[str(site)]) if d.name}
        pins=dict(line.split("==",1) for line in (PROJECT/"docs"/lock).read_text(encoding="utf-8-sig").splitlines() if "==" in line)
        report["runtime_pins"][lock]={"checked":len(pins),"differences":{k:[v,installed.get(k.lower().replace("_","-"))] for k,v in pins.items() if installed.get(k.lower().replace("_","-"))!=v}}
    report["node_pin_ok"]=report["node"][1:2]==["v22.23.4"]
    report["configs"]={p:(PROJECT/p).is_file() for p in ("config/platform-exports.json","config/production-styles.json","config/scene-requirements.schema.json","docs/phase7-runtime.lock",".agents/skills/reel-editor-pro/scripts/reel.ps1")}
    for name,path in (("memory",ROOT/"memory/studio/studio.sqlite3"),("ledger",ROOT/"evolution/studio/ledger.sqlite3")):
        db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
        try:
            report[name]=[str(path),db.execute("pragma integrity_check").fetchone()[0]]
            if name=="ledger":report["active"]=db.execute("select component from active").fetchall()
            else:report["profiles"]=db.execute("select json_extract(body,'$.category'),count(*) from memories where active=1 group by 1").fetchall()
        finally:db.close()
    report["engines"]={}
    for key,t in registry().items():
        if t["state"]=="verified":
            try:report["engines"][key]=health(t)
            except (OSError,ValueError,KeyError) as exc:report["engines"][key]=str(exc)
    print(json.dumps(report,indent=2))
