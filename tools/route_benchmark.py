"""Serial, equal-work benchmark. Every timed trial is a fresh browser invocation."""
import re
from route_engine import HOME,PROJECT,render_asset,read,save,fingerprint
import time

def run_benchmark():
    bench=HOME/"benchmarks"/str(time.time_ns())
    bench.mkdir(parents=True)
    policy=read(PROJECT/"config/routing-policy.json")
    scene=dict(id="comparison",start=0,end=1,visual="custom",composition=dict(background="#182e2c",layers=[
        dict(kind="ring",x=270,y=440,w=110,h=4,color="#edb970"),
        dict(kind="circle",x=200,y=440,w=19,dx=140,color="#f7ead4"),
        dict(kind="text",x=70,y=670,text="Motion study",size=45,color="#f7ead4")]))
    rows=[]
    # Alternating measured order reduces warm-cache and ordering bias.
    for phase,order in [("warmup",["remotion","hyperframes"]),("trial1",["hyperframes","remotion"]),
                        ("trial2",["remotion","hyperframes"])]:
        for engine in order:
            try:
                start=time.monotonic()
                path,m=render_asset(scene,engine,1080,1920,30,bench/phase,policy)
                log=(path.parent/"render.log").read_text(encoding="utf8",errors="replace")
                native=re.search(r"setup ([\d.]+)s .*?capture (?:([\d.]+)s).*?encode \(during capture\) ([\d.]+)s",log)
                m.update(startup_s=float(native[1]) if native else None,capture_s=float(native[2]) if native else None,
                         encode_s=float(native[3]) if native else None,wall_s=round(time.monotonic()-start,3))
                rows.append(dict(phase=phase,engine=engine,success=True,file=str(path),**{k:v for k,v in m.items() if k!="engine"}))
            except Exception as exc:rows.append(dict(phase=phase,engine=engine,success=False,error=str(exc)))
            save(bench/"results.json",rows)
    save(HOME/"latest-benchmark.json",dict(path=str(bench/"results.json"),workload="custom-canvas-1080x1920-30fps-1s"))
    print(bench,flush=True)


if __name__=="__main__":run_benchmark()
