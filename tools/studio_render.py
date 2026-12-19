"""Compile reviewed source-time cuts and captions, then render through OpenMontage."""
from fractions import Fraction
from pathlib import Path
import shutil
import uuid

from jsonschema import validate
from studio import UPSTREAM, digest, read, run, save, stage


def timestamp(seconds, scale, sep):
    value = round(seconds*scale)
    minutes, ticks = divmod(value, 60*scale)
    hours, minutes = divmod(minutes, 60)
    seconds, ticks = divmod(ticks, scale)
    return f"{hours:02}:{minutes:02}:{seconds:02}{sep}{ticks:0{len(str(scale))-1}}"


def build_project(plan, source, words):
    duration = Fraction(source["probe"]["format"]["duration"])
    if plan["source_sha256"] != source["sha256"]:
        raise ValueError("Plan belongs to another source")
    kept, removed, native, mapped = [], [], [], []
    elapsed = Fraction(0)
    last = Fraction(0)
    for i, item in enumerate(plan["keep"]):
        a,b = (Fraction(str(item[k])) for k in ("start","end"))
        if not (last <= a < b <= duration and item["reason"].strip()):
            raise ValueError("Invalid or overlapping source cut")
        if a > last:
            removed.append([float(last),float(a)])
        key=f"cut-{i+1}"
        kept.append(dict(id=key,source=[float(a),float(b)],output=[float(elapsed),float(elapsed+b-a)],
                         reason=item["reason"]))
        native.append(dict(id=key,source="original",in_seconds=float(a),out_seconds=float(b),
                           speed=1,layer="primary",reason=item["reason"]))
        for word in words:
            s,e=map(lambda n: Fraction(str(n)),(word["start"],word["end"]))
            if a < e and s < b:
                mapped.append(dict(id=word["id"],cut=key,source=[float(s),float(e)],
                                   output=[float(elapsed+max(s,a)-a),float(elapsed+min(e,b)-a)]))
        elapsed+=b-a
        last=b
    if not native:
        raise ValueError("Empty edit")
    if last<duration:
        removed.append([float(last),float(duration)])
    return native,dict(version=1,time_unit="seconds",speed=1,retained=kept,removed=removed,
                       word_map=mapped,duration=float(elapsed),tracks={"motion":[],"broll":[],"audio":[]})


def captions(directory, plan, timeline):
    by_id={w["id"]:w for w in timeline["word_map"]}
    rows=[]
    seen=set()
    for caption in plan["captions"]:
        first,last=caption["words"]
        ids=list(range(first,last+1))
        if not ids or any(i not in by_id or i in seen for i in ids):
            raise ValueError(f"Invalid word span {ids}")
        start,end=by_id[first],by_id[last]
        if start["cut"]!=end["cut"]:
            raise ValueError("Split caption at cut")
        a,b=start["output"][0],end["output"][1]
        if rows and a<rows[-1]["end"] or b<=a:
            raise ValueError("Invalid caption timing")
        seen.update(ids)
        rows.append(dict(start=a,end=b,**caption))
    if seen!=set(by_id):
        raise ValueError("Captions must account for every retained ASR word")
    for script in ("devanagari","roman"):
        ass=["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","WrapStyle: 0",
             "[V4+ Styles]","Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             "Style: Studio,Nirmala UI,66,&H00FFFFFF,&H00FFFFFF,&H001C1410,&H80140E0A,-1,0,0,0,100,100,0,0,1,4,1,2,110,145,325,1",
             "[Events]","Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
        srt=[]
        for n,row in enumerate(rows,1):
            text=row[script].strip()
            if not text or any(c in text for c in "{}\\"):
                raise ValueError("Caption requires plain text")
            a,b=row["start"],row["end"]
            srt.extend([str(n),f"{timestamp(a,1000,',')} --> {timestamp(b,1000,',')}",text,""])
            ass.append(f"Dialogue: 0,{timestamp(a,100,'.')},{timestamp(b,100,'.')},Studio,,0,0,0,,"
                       +text.replace("\n",r"\N"))
        (directory/f"{script}.ass").write_text("\n".join(ass)+"\n",encoding="utf-8-sig")
        (directory/f"{script}.srt").write_text("\n".join(srt)+"\n",encoding="utf8")
    save(directory/"caption-map.json",rows)


def compile_plan(job,plan,source):
    words_file=plan.get("words_file","words.json")
    if words_file not in {"words.json","review-words.json"}:
        raise ValueError("Unknown transcript variant")
    if plan.get("words_sha256") != digest(job/words_file):
        raise ValueError("Bind the plan to the exact reviewed word file SHA-256 before rendering")
    return build_project(plan,source,read(job/words_file))


def render(args):
    from tools.video.video_compose import VideoCompose
    from studio_qc import inspect
    job=args.job.resolve()
    source=read(job/"source.json")
    original=Path(source["path"])
    if digest(original)!=source["sha256"]:
        raise ValueError("Source changed since inspection")
    plan=read(args.plan)
    rev=job/("rev-"+uuid.uuid4().hex[:10])
    rev.mkdir()
    print(str(rev),flush=True)
    with stage(rev,"studio.timeline",[str(args.plan)],["edit_decisions.json","timeline.json","caption-map.json"]):
        cuts,timeline=compile_plan(job,plan,source)
        timeline.update(revision=rev.name,parent=plan.get("parent"),source_sha256=source["sha256"])
        save(rev/"semantic-plan.json",plan)
        save(rev/"timeline.json",timeline)
        captions(rev,plan,timeline)
        asset=dict(version="1.0",assets=[dict(id="original",type="video",path=str(original),
                   source_tool="user",scene_id="talk",license="User-authorized offline edit")])
        edit=dict(version="1.0",cuts=cuts,render_runtime="ffmpeg",renderer_family="presenter",
                  subtitles=dict(enabled=True,source=str(rev/f"{args.script}.ass"),font="Nirmala UI"),
                  metadata=dict(compose_target=dict(width=1080,height=1920,fit="cover"),
                                target_duration_seconds=timeline["duration"]))
        for name,obj in [("edit_decisions",edit),("asset_manifest",asset)]:
            validate(obj,read(UPSTREAM/f"schemas/artifacts/{name}.schema.json"))
            save(rev/f"{name}.json",obj)
    if shutil.disk_usage(rev).free < max(original.stat().st_size*3,2*2**30):
        raise RuntimeError("Insufficient render scratch space")
    for label,w,h in [("preview",360,640),("final",1080,1920)]:
        target=rev/f"{label}.mp4"
        scratch=rev/f"{label}-picture.mp4"
        with stage(rev,"openmontage.video_compose",[str(rev/"edit_decisions.json")],[scratch.name]) as event:
            # The local finishing pass owns ASS layout and the loudness filter.
            picture=dict(edit,subtitles={"enabled":False},metadata=dict(edit["metadata"],
                         compose_target=dict(width=w,height=h,fit="cover")))
            result=VideoCompose().execute(dict(operation="render",edit_decisions=picture,
                asset_manifest=asset,output_path=str(scratch),options=dict(subtitle_burn=False)))
            review=(result.data or {}).get("final_review",{})
            save(rev/f"{label}-native-review.json",review)
            event["native_review"]=review.get("status")
            if not result.success or review.get("status")!="pass":
                raise RuntimeError(result.error or str(review.get("issues_found")))
        with stage(rev,"ffmpeg.caption_normalize",[scratch.name,args.script],[target.name]):
            try:
                # Decode dialogue once. AAC priming on separately encoded native cuts
                # accumulates audible offset; trim original PCM before the final encode.
                branches=[]
                for i,cut in enumerate(cuts):
                    a,b=cut["in_seconds"],cut["out_seconds"]
                    branches.append(f"[1:a:0]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]")
                labels="".join(f"[a{i}]" for i in range(len(cuts)))
                branches.append(f"{labels}concat=n={len(cuts)}:v=0:a=1,loudnorm=I=-16:LRA=11:TP=-1.5[out]")
                run("ffmpeg","-v","error","-i",scratch,"-i",original,"-filter_complex",";".join(branches),
                    "-map","0:v:0","-map","[out]","-vf",f"ass={args.script}.ass,fps={args.fps}",
                    "-ar","48000","-c:v","libx264",
                    "-threads","4","-preset","veryfast","-crf","19","-pix_fmt","yuv420p","-c:a",
                    "aac","-b:a","192k","-movflags","+faststart",target,cwd=rev)
            finally:
                scratch.unlink(missing_ok=True)
        with stage(rev,"studio.qc",[target.name],[f"{label}-quality.json"]) as event:
            report=inspect(target,w,h,args.fps,timeline,source,args.script)
            save(rev/f"{label}-quality.json",report)
            event["checks"]=report["checks"]
            if not all(report["checks"].values()):
                raise RuntimeError(f"{label} failed QC: {report['checks']}")





