"""Compile a locked storyboard into isolated seekable HTML shots and a synced preview."""
import json
import re
import shutil
from pathlib import Path
from html import escape

from maker.director.motion import motion_sheet, stage_actions
from maker.director.workflow import write, record_time
from maker.protocol.media import contained, sha256
from maker.protocol.trajectory import Track
from .bundler import load_manifest

TEMPLATES = Path(__file__).parents[1]/"renderers"/"templates"


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def js(obj):
    return json.dumps(obj, ensure_ascii=False).replace("<", r"\u003c")


def compile_shots(director, recipe, variant="main", pilot=None, *, pick=None, trial_dir=None, final=False):
    root = recipe.resolve().parent
    data = read(recipe)
    board = read(director/"storyboard.json")
    sheet = motion_sheet(board)
    if sheet["timing"] != "audio_locked" or sheet["unplanned"]:
        raise ValueError("需锁音并补齐所有动作")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", variant):
        raise ValueError("非法版本名")
    if variant != "main" and variant not in data.get("variants", {}):
        raise ValueError("未声明的机位")
    if pick:
        from .audition import verify_pick
        verify_pick(director, recipe, pick, variant)
    if trial_dir and not pilot:
        raise ValueError("试镜目录只能用于试镜")
    if final and pilot:
        raise ValueError("试镜不能编译为终片")
    base = trial_dir or root/("cut_"+variant+("_trial" if pilot else "_final" if final else ""))
    bundle = base/"bundle"
    shots = []
    for seq in board["plan"]["sequences"]:
        for h in seq["shots"]:
            k = h["shot_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", k):
                raise ValueError("非法镜号")
            opt = dict(data["shots"][k])
            opt.update(data.get("variants",{}).get(variant,{}).get(k,{}))
            shots.append(dict(opt, id=k, start=h["start_frame"], end=h["end_frame"]))
    if len({s["id"].casefold() for s in shots}) != len(shots):
        raise ValueError("重复镜号")
    config=dict(fps=sheet["fps"],background=data.get("background","#111"),
                subtitles=data.get("subtitles",[]),captions=data.get("captions",True))
    w,h=data["width"],data["height"]
    master=contained(root,data["audio"])
    expected=(board["plan"].get("audio_timeline") or {}).get("audio_sha256")
    if expected and sha256(master)!=expected:
        raise ValueError("主音轨与导演包锁定版本不一致")
    sound="audio/master"+master.suffix
    acts=[dict(transition_in="hard_cut",transition_sec=0,renderer="html2d",act_id=s["id"],duration_frames=s["end"]-s["start"],html_path="scenes/"+s["id"]+".html",
               props={"contact":s.get("contact",[.5,.5,.42])}) for s in shots]
    for act, shot in zip(acts, shots):
        if "blender_scene" in shot:
            act.update(mode="blender_scene", blender_scene=shot["blender_scene"])
        if "trajectory" in shot:
            track = Track.for_act(shot["trajectory"], act["duration_frames"])
            act["props"]["trajectory"] = track.model_dump(mode="json")
    manifest=dict(job_slug=data["slug"]+"_"+variant,project_name=data["title"],width=w,height=h,
                  fps=sheet["fps"],render_mode="final" if final else "preview",acts=acts,audio=dict(master_audio_path=sound))
    for sub in ("scenes","audio","vendor","images"):
        (bundle/sub).mkdir(parents=True,exist_ok=True)
    write(bundle/"render_manifest.json",manifest)
    load_manifest(bundle)
    shutil.copyfile(master,bundle/sound)
    actions=bundle/"actions.json"
    # Only rewrite a compiler-owned action table.
    if actions.exists() and (base/"compiled.json").exists() and read(actions)==read(base/"compiled.json")["actions"]:
        actions.unlink()
    stage_actions(director,bundle)
    beats=read(actions)["beats"]
    selected=set(data["shots"])
    if pilot:
        from .pilot import select
        selected=select(beats,pilot)
    paths=[]
    for name in ("stagekit.js","mechanics.js","shot.js"):
        shutil.copyfile(TEMPLATES/name,bundle/"vendor"/name)
        paths.append("vendor/"+name)
    common=contained(root,data["common"])
    shutil.copyfile(common,bundle/"vendor"/"scene.js")
    paths.append("vendor/scene.js")
    assets={}
    for k,src in data.get("images",{}).items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+",k):
            raise ValueError("非法素材名")
        p=contained(root,src)
        assets[k]="images/"+k+p.suffix
        shutil.copyfile(p,bundle/assets[k])
    for act in acts:
        act["extra_assets"]=paths+list(assets.values())
    write(bundle/"render_manifest.json",manifest)
    load_manifest(bundle)
    def page(rows, prefix, player=False):
        warning = ('<aside style="position:fixed;top:0;background:#161616;color:white">仅 HTML 底层 · Blender 前景待 Windows 合成</aside>'
                   if player and any("blender_scene" in row for row in rows) else "")
        images="".join(f'<img hidden id="{k}" src="{escape(prefix+v)}">' for k,v in assets.items())
        scripts="".join(f'<script src="{prefix+p}"></script>' for p in paths)
        bodies=[]
        for row in rows:
            body=contained(root,row["script"]).read_text(encoding="utf8")
            bodies.append(f'{js(row["id"])}:function(api){{\n{body}\n}}')
        return f"""<!doctype html><html lang="zh"><meta charset="utf-8"><title>{escape(data['title'])}</title>
<style>*{{margin:0}}body{{background:#101214;display:grid;place-items:center;height:100vh;overflow:hidden}}canvas{{display:block;max-width:100vw;max-height:100vh}}audio{{position:fixed;bottom:1%;width:min(92vw,440px)}}</style>
{warning}{images}<canvas width="{w}" height="{h}"></canvas>{scripts}
<audio id="track" {'controls src="'+prefix+sound+'"' if player else 'hidden'}></audio>
<script>'use strict';
const shots={js(rows)},config={js(config)},paint={{{','.join(bodies)}}};
const photos=Object.fromEntries([...document.images].map(i=>[i.id,i]));
const canvas=document.querySelector('canvas'),audio=document.getElementById('track');
const ready=Promise.all(Object.values(photos).map(i=>i.decode()));
function show(f){{
 f=Math.min(shots.at(-1).end-1,Math.max(0,Math.floor(f)));
 const s=shots.find(s=>s.start<=f&&f<s.end);
 drawShot(canvas,s,f,config,photos,paint[s.id]);
}}
window.seekFrame=async (f,fps=config.fps)=>{{
 await ready;
 const s=shots[0];
 show(s.start+Math.round(f*config.fps/fps));
}};
ready.then(()=>show(shots[0].start));
{(TEMPLATES/'playback.js').read_text() if player else ''}
</script></html>"""
    for s,a in zip(shots,acts):
        if s["id"] in selected:
            write(bundle/a["html_path"],page([s],"../"))
    if not pilot:
        write(base/"preview.html",page(shots,"bundle/",True))
    write(base/"compiled.json",dict(actions=read(actions),selected=sorted(selected),variant=variant))
    if not trial_dir:
        record_time(director,"compose",variant=variant,trial=pilot,
                    picked=read(pick)["scene_digest"] if pick else None)
    return bundle
