"""Resolve a visual generation request to the currently qualified local fallback."""
from copy import deepcopy

from jsonschema import validate

SCHEMA = {
    "type":"object","additionalProperties":False,"required":["description","fallback"],
    "properties":{
        "description":{"type":"string","minLength":1,"maxLength":500},
        "fallback":{"enum":["original","linked-rings"]},
    },
}

def resolve(request):
    validate(request,SCHEMA)
    return dict(brief=request["description"],provider=None,status="unavailable",
                fallback=request["fallback"],generated_asset=None,
                inspection_required=["decoded frames","rights and provenance","semantic review"])

def prepare(plan):
    plan=deepcopy(plan)
    for scene in plan["scenes"]:
        if "generative_brief" not in scene:
            continue
        result=resolve(scene["generative_brief"])
        conflicts={"advanced","composition","template","memory_asset"}.intersection(scene)
        if result["fallback"]=="linked-rings" and scene.get("advanced")==dict(operation="linked-rings",device="CPU"):
            conflicts.discard("advanced")
        if conflicts: raise ValueError("Generation brief supplies its own fallback")
        scene["visual"]="speaker" if result["fallback"]=="original" else "custom"
        if result["fallback"]=="linked-rings":
            scene["advanced"]=dict(operation="linked-rings",device="CPU")
    return plan
