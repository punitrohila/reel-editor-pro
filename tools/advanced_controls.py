"""Bounded process controls and cached output replay on Phase 7 adapters."""
import sys
import tempfile
from pathlib import Path
from advanced_visual import DATA, asset
from route_engine import execute, read, save, PROJECT, ROOT

def run(revision):
    policy=read(PROJECT/"config/routing-policy.json")
    results={}
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        work=Path(tmp)
        for name,cfg,error in [
            ("timeout",dict(render_timeout=.5),TimeoutError),
            ("headroom",dict(min_free_mib=1000000),MemoryError),
            ("rss",dict(process_tree_mib=1),MemoryError)]:
            try:execute([sys.executable,"-I","-c","import time;time.sleep(10)"],work,work/(name+".log"),dict(policy,**cfg))
            except error as exc:results[name]=str(exc)
            else:raise AssertionError(name+" limit not enforced")
        execute([sys.executable,"-I","-c","print(1)"],work,work/"control.log",policy)
        assert (work/"control.log").read_text().strip()=="1"
        results["queue_recovered"]=True
    folder=ROOT/"routing/jobs"/revision
    for scene in read(folder/"direction.json")["scenes"]:
        if "advanced" not in scene:continue
        half=scene["advanced"]["operation"]=="linked-rings"
        path,m=asset(scene,540 if half else 1080,960 if half else 1920,policy)
        assert m["cached"] and path.is_file()
        results[scene["id"]]=dict(cache=True,sha256=m["sha256"])
    save(DATA/"phase7-controls.json",results)
    print(results)
if __name__=="__main__":run(sys.argv[1])
