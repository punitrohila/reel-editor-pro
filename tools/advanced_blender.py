"""Reviewed Blender background script. Reads only the worker's numerical job file."""
import json
import math
from pathlib import Path
import sys
import bpy
from mathutils import Vector

job=Path(sys.argv[sys.argv.index("--")+1]).resolve()
p=json.loads(job.read_text())
out=job.parent
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.render.engine="CYCLES" if p["device"] in ("CPU","GPU") else "CYCLES"
s.cycles.samples=2
s.cycles.use_denoising=False
s.cycles.max_bounces=2
if p["device"]=="GPU":
    prefs=bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type="OPTIX"
    prefs.get_devices()
    gpu=[d for d in prefs.devices if d.type=="OPTIX"]
    if not gpu:raise RuntimeError("no OPTIX device")
    for d in prefs.devices:d.use=d in gpu
    s.cycles.device="GPU"
else:s.cycles.device="CPU"
s.render.threads_mode="FIXED";s.render.threads=6
s.render.resolution_x=p["w"];s.render.resolution_y=p["h"];s.render.resolution_percentage=100
s.render.fps=30;s.frame_start=1;s.frame_end=p["frames"]
s.render.image_settings.file_format="PNG";s.render.image_settings.color_mode="RGBA"
s.render.film_transparent=True;s.render.filepath="//frames/"
(out/"frames").mkdir(exist_ok=True)
def material(name,rgba,metal):
    m=bpy.data.materials.new(name);m.diffuse_color=rgba;m.use_nodes=True
    bs=m.node_tree.nodes.get("Principled BSDF");bs.inputs["Base Color"].default_value=rgba
    bs.inputs["Metallic"].default_value=metal;bs.inputs["Roughness"].default_value=.28
    return m
gold=material("Warm brass",(.76,.40,.10,1),.58)
teal=material("Patinated teal",(.075,.37,.34,1),.42)
for i in range(3):
    bpy.ops.mesh.primitive_torus_add(location=((i-1)*.74,0,0),major_radius=.61,minor_radius=.095,major_segments=48,minor_segments=12)
    obj=bpy.context.object;obj.name=["Action","Agency","Endorsement"][i]
    obj.data.materials.append([gold,teal,gold][i])
    for poly in obj.data.polygons:poly.use_smooth=True
    for frame,t in ((1,0),(p["frames"],1)):
        obj.rotation_euler=(math.radians(52+i*16+12*t),math.radians(8*i+10*t),.12*i+.21*t)
        obj.keyframe_insert(data_path="rotation_euler",frame=frame)
def look(obj,point):
    obj.rotation_euler=(Vector(point)-obj.location).to_track_quat("-Z","Y").to_euler()
bpy.ops.object.camera_add(location=(.4,-8.3,3.2));cam=bpy.context.object;s.camera=cam
cam.data.lens=45;cam.data.dof.use_dof=True;cam.data.dof.focus_distance=8.8;cam.data.dof.aperture_fstop=8
for frame,x in ((1,.4),(p["frames"],-.4)):
    cam.location.x=x;look(cam,(0,0,0));cam.keyframe_insert(data_path="location",frame=frame);cam.keyframe_insert(data_path="rotation_euler",frame=frame)
for pos,energy,color in [((-3,-4,5),650,(1,.84,.61)),((3,-1,2),420,(.53,.85,1)),((0,3,4),880,(1,.91,.73))]:
    bpy.ops.object.light_add(type="AREA",location=pos);light=bpy.context.object;light.data.energy=energy;light.data.shape="DISK";light.data.size=4;light.data.color=color;look(light,(0,0,0))
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(out/"linked-actions.blend"))
bpy.ops.render.render(animation=True)
