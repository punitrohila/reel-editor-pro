"""Merge approved scoped finishing settings with explicit per-job controls."""
from studio_memory import Store
from memory_context import context

def resolve(spec):
    brand=spec.get("brand","");space=spec.get("space","studio")
    st=Store(space)
    try:
        ctx=context(st,brand=brand,project=spec.get("project",""),query="caption palette production platform reference",budget=6000)
        result={}
        if brand:
            for row in st.search(brand=brand,category="brand",limit=-1):
                if row["brand"]==brand and row["approval"]=="approved" and row["key"]=="production":
                    result={k:v for k,v in row["payload"].items() if k in ("accent","style","platform","script","brand_assets","font")}
                    break
        if "caption.script" in ctx["rules"]:result["script"]=ctx["rules"]["caption.script"]["value"]
        return dict(result,**{k:v for k,v in spec.items() if k not in ("space","project")}),dict(space=space,brand=brand,
              record_ids=[r["id"] for r in ctx["records"]],rules=ctx["rules"])
    finally:st.db.close()
