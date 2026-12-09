"""Turn a clip plan into a NEW CapCut desktop project (draft) that opens with the cuts already on the timeline.

- Main track: the speaking segments, cut straight from the original .MOV files (nothing is re-encoded).
- Overlay track: b-roll cutaways, muted, so the speaker's audio carries on underneath.
- Text tracks: the hook (first seconds), English captions, and any closing text.

Only creates new draft folders. The user's existing CapCut projects are read as format templates, never written.
root_meta_info.json (CapCut's project list) is backed up before a new entry is added.
Usage:  python capcut_export.py <clip id> [...]      (CapCut must be closed)
"""
import copy, json, os, shutil, sys, time, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAFTS = os.path.join(os.environ["LOCALAPPDATA"], "CapCut", "User Data", "Projects", "com.lveditor.draft")
VIDEO_TEMPLATE = "1206"        # user's own project on the same footage: video segment / material format
TEXT_TEMPLATE = "0713-copy"    # user's project with captions: text format + the Poppins font they use
HOOK_DUR = 3.5
US = 1_000_000


def uid():
    return str(uuid.uuid4()).upper()


def us(t):
    return int(round(t * US))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def by_id(materials):
    out = {}
    for kind, arr in materials.items():
        if isinstance(arr, list):
            for x in arr:
                if isinstance(x, dict) and "id" in x:
                    out[x["id"]] = (kind, x)
    return out


class Builder:
    def __init__(self):
        self.vt = load(os.path.join(DRAFTS, VIDEO_TEMPLATE, "draft_content.json"))
        self.tt = load(os.path.join(DRAFTS, TEXT_TEMPLATE, "draft_content.json"))
        main = self.vt["tracks"][0]
        self.seg_tpl = main["segments"][0]
        self.vmat_tpl = next(v for v in self.vt["materials"]["videos"] if v["id"] == self.seg_tpl["material_id"])
        refs = by_id(self.vt["materials"])
        self.aux_tpl = [refs[r] for r in self.seg_tpl["extra_material_refs"]]  # (kind, obj): speed, canvas, ...
        self.main_track_tpl = {k: v for k, v in main.items() if k != "segments"}
        self.overlay_track_tpl = {k: v for k, v in self.vt["tracks"][1].items() if k != "segments"}
        texts = self.tt["materials"]["texts"]
        self.sub_tpl = next(x for x in texts if x["type"] == "subtitle")
        self.text_tpl = next(x for x in texts if x["type"] == "text")
        ttracks = [t for t in self.tt["tracks"] if t["type"] == "text"]
        self.tseg_tpl = ttracks[0]["segments"][0]
        self.sub_track_tpl = {k: v for k, v in ttracks[0].items() if k != "segments"}
        self.text_track_tpl = {k: v for k, v in ttracks[1].items() if k != "segments"}
        anim = by_id(self.tt["materials"])[self.tseg_tpl["extra_material_refs"][0]][1]
        self.anim_tpl = {**anim, "animations": []}
        self.font = json.loads(self.sub_tpl["content"])["styles"][0]["font"]
        self.sources = {c["file"][:-4]: c for c in load(os.path.join(ROOT, "clips.json"))}

    # ---------- video ----------
    def video_segment(self, src, s_in, dur, t_at, track_index, volume):
        info = self.sources[src]
        mat = copy.deepcopy(self.vmat_tpl)
        mat.update(id=uid(), path=info["path"].replace("\\", "/"), material_name=f"{src}.MOV",
                   duration=us(info["dur"]), width=2160, height=3840, has_audio=True,
                   local_material_id=str(uuid.uuid4()), unique_id=uuid.uuid4().hex)
        self.materials["videos"].append(mat)
        refs = []
        for kind, obj in self.aux_tpl:
            a = copy.deepcopy(obj); a["id"] = uid()
            self.materials[kind].append(a); refs.append(a["id"])
        seg = copy.deepcopy(self.seg_tpl)
        seg.update(id=uid(), material_id=mat["id"], extra_material_refs=refs,
                   source_timerange={"start": us(s_in), "duration": us(dur)},
                   target_timerange={"start": us(t_at), "duration": us(dur)},
                   volume=volume, last_nonzero_volume=1.0, render_index=track_index,
                   track_render_index=track_index, keyframe_refs=[], common_keyframes=[])
        return seg

    # ---------- text ----------
    def text_segment(self, text, a, b, kind, track_index):
        tpl = self.sub_tpl if kind == "caption" else self.text_tpl
        size = {"caption": 8.0, "hook": 11.0, "end": 12.0}[kind]
        y = {"caption": -0.52, "hook": 0.58, "end": 0.0}[kind]
        n = len(text.encode("utf-16-le")) // 2
        style = {"fill": {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [1.0, 1.0, 1.0]}}},
                 "font": self.font, "range": [0, n], "size": size, "bold": True,
                 "shadows": [{"alpha": 0.9, "angle": -45.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}},
                              "diffuse": 0.25, "distance": 4.0, "feather": 0.3}]}
        mat = copy.deepcopy(tpl)
        mat.update(id=uid(), content=json.dumps({"styles": [style], "text": text}, ensure_ascii=False),
                   base_content="", recognize_task_id="", recognize_text="", group_id="",
                   words={"start_time": [], "end_time": [], "text": []},
                   current_words={"start_time": [], "end_time": [], "text": []},
                   font_size=size, font_path=self.font["path"], font_resource_id=self.font.get("id", ""),
                   text_color="#FFFFFF", alignment=1, typesetting=0, line_max_width=0.82,
                   background_color="", background_alpha=1.0, border_color="", has_shadow=True,
                   shadow_color="#000000", relevance_segment=[])
        self.materials["texts"].append(mat)
        anim = copy.deepcopy(self.anim_tpl); anim["id"] = uid()
        self.materials["material_animations"].append(anim)
        seg = copy.deepcopy(self.tseg_tpl)
        seg.update(id=uid(), material_id=mat["id"], extra_material_refs=[anim["id"]], source_timerange=None,
                   target_timerange={"start": us(a), "duration": us(b - a)},
                   render_index=14000 + track_index, track_render_index=track_index, keyframe_refs=[], common_keyframes=[])
        seg["clip"] = {"scale": {"x": 1.0, "y": 1.0}, "rotation": 0.0, "transform": {"x": 0.0, "y": y},
                       "flip": {"vertical": False, "horizontal": False}, "alpha": 1.0}
        return seg

    # ---------- whole draft ----------
    def content(self, plan):
        d = copy.deepcopy(self.vt)
        self.materials = d["materials"]
        for k, v in self.materials.items():
            if isinstance(v, list): v.clear()
        self.materials.setdefault("texts", []); self.materials.setdefault("material_animations", [])
        main, over, caps, extra = [], [], [], []
        t = 0.0
        for seg in plan["segments"]:
            dur = seg["out"] - seg["in"]
            main.append(self.video_segment(seg["src"], seg["in"], dur, t, 0, 1.0))
            for b0, b1, bsrc, bin_ in seg.get("broll", []):
                a, b = max(b0, seg["in"]), min(b1, seg["out"])
                if b - a >= 0.2:
                    over.append(self.video_segment(bsrc, bin_, b - a, t + a - seg["in"], 1, 0.0))
            for a, b, text in seg.get("captions", []):
                a2, b2 = max(a, seg["in"]), min(b, seg["out"])
                if b2 - a2 > 0.05 and text.strip():
                    caps.append(self.text_segment(text.strip(), t + a2 - seg["in"], t + b2 - seg["in"], "caption", 2))
            for a, b, text in seg.get("texts", []):
                a2, b2 = max(a, seg["in"]), min(b, seg["out"])
                if b2 - a2 > 0.3 and text.strip():
                    extra.append(self.text_segment(text.strip(), t + a2 - seg["in"], t + b2 - seg["in"], "end", 3))
            t += dur
        if plan.get("hook", "").strip():
            extra.insert(0, self.text_segment(plan["hook"].strip(), 0.0, min(HOOK_DUR, t), "hook", 3))
        tracks = [{**copy.deepcopy(self.main_track_tpl), "id": uid(), "segments": main}]
        if over: tracks.append({**copy.deepcopy(self.overlay_track_tpl), "id": uid(), "segments": over})
        if caps: tracks.append({**copy.deepcopy(self.sub_track_tpl), "id": uid(), "segments": caps})
        if extra: tracks.append({**copy.deepcopy(self.text_track_tpl), "id": uid(), "segments": extra})
        d.update(id=uid(), name="", duration=us(t), tracks=tracks, relationships=[])
        for k, v in d.get("keyframes", {}).items():
            if isinstance(v, list): v.clear()
        return d, t


def register(name, draft_id, folder, dur_us):
    """Add the new draft to CapCut's project list (backup first)."""
    rp = os.path.join(DRAFTS, "root_meta_info.json")
    shutil.copy2(rp, rp + f".before-serbina-{time.strftime('%Y%m%d-%H%M%S')}")
    r = load(rp)
    entry = copy.deepcopy(next(x for x in r["all_draft_store"] if x["draft_name"] == VIDEO_TEMPLATE))
    fold = os.path.join(DRAFTS, folder).replace("\\", "/")
    now = int(time.time() * US)
    entry.update(draft_cover="", draft_fold_path=fold, draft_id=draft_id, draft_name=name,
                 draft_json_file=fold + "\\draft_content.json", draft_timeline_materials_size=0,
                 tm_draft_create=now, tm_draft_modified=now, tm_duration=dur_us)
    r["all_draft_store"] = [x for x in r["all_draft_store"] if x.get("draft_fold_path") != fold]
    r["all_draft_store"].insert(0, entry)
    save(r, rp)


def export(plan, b):
    name = f"Serbina {plan['title']}".replace("/", "-").replace("\\", "-").replace(":", "")
    folder = name
    dst = os.path.join(DRAFTS, folder)
    if os.path.exists(dst):
        # only ever replace a draft this script made
        meta = load(os.path.join(dst, "draft_meta_info.json"))
        if not meta.get("serbina_clipper"): raise SystemExit(f"{dst} exists and is not ours; not touching it")
        shutil.rmtree(dst)
    d, total = b.content(plan)
    os.makedirs(os.path.join(dst, "Timelines", d["id"]))
    save(d, os.path.join(dst, "draft_content.json"))
    save(d, os.path.join(dst, "Timelines", d["id"], "draft_content.json"))
    now = int(time.time() * US)
    save({"config": {"color_space": -1, "hdr_vivid": False, "mixed_track_mode_on": False, "render_index_track_mode_on": False,
                     "use_float_render": False}, "create_time": now, "id": uid(), "main_timeline_id": d["id"],
          "timelines": [{"create_time": now, "id": d["id"], "is_marked_delete": False, "name": "Timeline 01", "update_time": now}],
          "update_time": now, "version": 0}, os.path.join(dst, "Timelines", "project.json"))
    meta = load(os.path.join(DRAFTS, VIDEO_TEMPLATE, "draft_meta_info.json"))
    draft_id = uid()
    fold = dst.replace("\\", "/")
    for grp in meta.get("draft_materials", []):
        if isinstance(grp.get("value"), list): grp["value"] = []
    meta.update(draft_cover="", draft_fold_path=fold, draft_id=draft_id, draft_name=name,
                draft_root_path=DRAFTS, tm_draft_create=now, tm_draft_modified=now, tm_duration=d["duration"],
                serbina_clipper=True)
    save(meta, os.path.join(dst, "draft_meta_info.json"))
    with open(os.path.join(dst, "draft_settings"), "w", encoding="utf-8") as f:
        f.write(f"[General]\ndraft_create_time={now // US}\ndraft_last_edit_time={now // US}\nreal_edit_seconds=0\nreal_edit_keys=0\n")
    register(name, draft_id, folder, d["duration"])
    counts = [(t["type"], len(t["segments"])) for t in d["tracks"]]
    print(f"{plan['id']}: '{name}'  {total:.1f}s  tracks={counts}")


if __name__ == "__main__":
    import subprocess
    if "capcut.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe"], capture_output=True, text=True).stdout.lower():
        raise SystemExit("CapCut is running - close it first (it would overwrite the project list)")
    plans = {p["id"]: p for p in load(os.path.join(ROOT, "plans.json"))["clips"]}
    b = Builder()
    for cid in (list(plans) if sys.argv[1:] in ([], ["all"]) else sys.argv[1:]):
        export(plans[cid], b)
