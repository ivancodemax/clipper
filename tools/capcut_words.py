"""Edit a CapCut draft in place: one-word-at-a-time captions + extra b-roll, following the user's own cut.

Reads the user's edited timeline (their cuts win), maps each caption word from source time to where it now sits,
and replaces the sentence captions with fast single-word captions (keywords in yellow).
B-roll is added only in gaps of the overlay track. The whole draft folder is backed up first.
Usage:  python capcut_words.py approach        (CapCut must be closed)
"""
import copy, difflib, json, os, re, shutil, subprocess, sys, time, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAFTS = os.path.join(os.environ["LOCALAPPDATA"], "CapCut", "User Data", "Projects", "com.lveditor.draft")
US = 1_000_000
YELLOW = [1.0, 0.83, 0.0]

CLIPS = {
    "approach": {
        "folder": "Serbina 1. How I approach strangers",
        # (source file, from, to, English line) in source time
        "lines": [
            ("IMG_7305", 8.8, 13.6, "The goal is not to get people to take the flyer"),
            ("IMG_7305", 14.2, 17.7, "The goal is to get their number, get their interest"),
            ("IMG_7305", 17.7, 20.37, "So at the market, how do you approach people?"),
            ("IMG_7305", 20.37, 23.6, "If you just hand out flyers, all you get is a high five"),
            ("IMG_7305", 24.0, 27.1, "What I usually do is, I just greet them"),
            ("IMG_7305", 27.1, 31.3, "Hello, good morning! Do you stay around here?"),
            ("IMG_7306", 0.0, 1.3, "Talk with them, like"),
            ("IMG_7306", 1.4, 3.2, "Hey, why are you here?"),
            ("IMG_7306", 3.2, 4.5, "You live nearby?"),
            ("IMG_7306", 4.5, 6.6, "Always come to this pasar to buy groceries?"),
            ("IMG_7306", 6.6, 7.85, "Or here to eat?"),
            ("IMG_7306", 7.85, 10.6, "Have a conversation, connect with them first"),
            ("IMG_7306", 10.7, 15.2, "They're more willing to talk when you engage them"),
            # Mandarin: translated, so words are spread evenly over each phrase (zh phrase timings)
            ("IMG_7307", 13.4, 14.34, "Then I ask:", True),
            ("IMG_7307", 14.34, 15.92, "actually, I'm not here to shop today", True),
            ("IMG_7307", 15.92, 16.66, "I just want to ask,", True),
            ("IMG_7307", 16.66, 18.38, "if you move house", True),
            ("IMG_7307", 18.9, 22.08, "do you want to live somewhere familiar?", True),
            ("IMG_7307", 22.22, 24.76, "Or you don't mind moving further out?", True),
            ("IMG_7307", 25.12, 26.52, "I'm just doing a survey", True),
            ("IMG_7323", 0.0, 3.95, "They'll be shocked and worried. Just say: don't worry, I'll meet you a second time"),
            ("IMG_7323", 4.4, 9.88, "Get the number, then: I'll meet you a second time, explain how we should plan this, how we can work"),
            ("IMG_7323", 9.88, 15.4, "your finances, and how we plan the timeline. I will assist you. That's how you secure the second appointment"),
        ],
        "keywords": {"goal", "flyer", "flyers", "number", "interest", "approach", "high", "five", "greet", "conversation",
                     "connect", "engage", "familiar", "survey", "shocked", "worried", "second", "appointment", "finances", "assist"},
        # (timeline from, to, source, source in): Serbina at work while she explains
        "broll": [
            (17.8, 21.7, "IMG_7316", 4.5),    # "Hello, good morning! Do you stay around here?"
            (29.5, 32.2, "IMG_7317", 49.5),   # "connect with them first"
            (34.4, 36.8, "IMG_7319", 2.0),    # "when you engage them"
            (39.3, 41.7, "IMG_7318", 14.0),   # "if you move house"
            (45.5, 48.2, "IMG_7319", 22.8),   # "or you don't mind moving further out?"
            (58.5, 61.2, "IMG_7312", 15.5),   # "how we plan your finances"
            (62.3, 65.1, "IMG_7317", 97.0),   # "secure the second appointment" - phones out
        ],
    },
}


def uid(): return str(uuid.uuid4()).upper()
def us(t): return int(round(t * US))
def load(p):
    with open(p, encoding="utf-8") as f: return json.load(f)
def norm(w): return re.sub(r"[^a-z0-9']", "", w.lower())


def whisper_words(src):
    t = load(os.path.join(ROOT, "transcripts_v2", f"{src}.json"))
    return [(a, b, w.strip()) for s in t["en"] for a, b, w in s["words"] if w.strip()]


def time_words(src, a, b, text, even=False):
    """Give each word of the English line a start/end in source time, anchored on Whisper's word timings."""
    toks = [w for w in text.split() if norm(w)]
    ww = [] if even else [x for x in whisper_words(src) if a <= (x[0] + x[1]) / 2 <= b]
    if ww: a, b = max(a, ww[0][0]), min(b, max(ww[-1][1], ww[0][0] + 0.3))
    times = [None] * len(toks)
    sm = difflib.SequenceMatcher(a=[norm(t) for t in toks], b=[norm(x[2]) for x in ww], autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            times[blk.a + k] = ww[blk.b + k][0]
    # fill unmatched runs between anchors, weighted by word length
    anchors = [(-1, a)] + [(i, t) for i, t in enumerate(times) if t is not None] + [(len(toks), b)]
    for (i0, t0), (i1, t1) in zip(anchors, anchors[1:]):
        run = list(range(i0 + 1, i1))
        if not run: continue
        start = t0 if i0 < 0 else max(t0, t0 + 0.12)
        w = [len(norm(toks[i])) + 2 for i in run]
        span = max(t1 - start, 0.12 * len(run))
        acc = start
        for i, wi in zip(run, w):
            times[i] = acc; acc += span * wi / sum(w)
    for i in range(1, len(times)):                       # keep order, min 0.1s apart
        times[i] = max(times[i], times[i - 1] + 0.1)
    if times and times[-1] > b - 0.12:                   # squeeze back inside this line's window
        k = (b - 0.12 - a) / max(times[-1] - a, 1e-6)
        times = [a + (t - a) * k for t in times]
    ends = [min(times[i + 1], times[i] + 0.9) if i + 1 < len(times) else min(b, times[i] + 0.9) for i in range(len(times))]
    ends = [max(e, t + 0.1) for t, e in zip(times, ends)]
    return [(t, e, w) for t, e, w in zip(times, ends, toks)]


def place(main_segs, src, t0, t1):
    """Source time -> timeline time through the user's cuts. A word goes in the cut holding most of it, once."""
    best = None
    for s, path in main_segs:
        if os.path.basename(path)[:-4] != src: continue
        ss, sd = s["source_timerange"]["start"] / US, s["source_timerange"]["duration"] / US
        ts = s["target_timerange"]["start"] / US
        a, b = max(t0, ss), min(t1, ss + sd)
        if t0 < ss - 0.3 or b - a < 0.05: continue
        if best is None or b - a > best[0]: best = (b - a, ts + a - ss, ts + b - ss)
    return [best[1:]] if best else []


def run(cid):
    cfg = CLIPS[cid]
    if "capcut.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe"], capture_output=True, text=True).stdout.lower():
        raise SystemExit("CapCut is running - close it first, or it will overwrite these changes")
    proj = os.path.join(DRAFTS, cfg["folder"])
    tl = load(os.path.join(proj, "Timelines", "project.json"))["main_timeline_id"]
    paths = [os.path.join(proj, "draft_content.json"), os.path.join(proj, "Timelines", tl, "draft_content.json")]
    paths += [p.replace("draft_content.json", "template-2.tmp") for p in paths
              if os.path.exists(p.replace("draft_content.json", "template-2.tmp"))]
    d = load(paths[1])
    bdir = os.path.join(ROOT, "capcut_backups", f"{cid}-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copytree(proj, bdir)
    print("backup:", bdir)

    m = d["materials"]
    vids = {v["id"]: v for v in m["videos"]}
    texts = {t["id"]: t for t in m["texts"]}
    video_tracks = [t for t in d["tracks"] if t["type"] == "video"]
    main = video_tracks[0]
    main_segs = [(s, vids[s["material_id"]]["path"]) for s in main["segments"]]
    cap_track = next(t for t in d["tracks"] if t["type"] == "text" and any(texts[s["material_id"]]["type"] == "subtitle" for s in t["segments"]))

    # ---- captions: one word at a time ----
    tpl_seg = cap_track["segments"][0]
    tpl_mat = texts[tpl_seg["material_id"]]
    style0 = json.loads(tpl_mat["content"])["styles"][0]
    old_ids = {s["material_id"] for s in cap_track["segments"]}
    old_refs = {r for s in cap_track["segments"] for r in s["extra_material_refs"]}
    tpl_refs = {x["id"]: (k, x) for k, arr in m.items() if isinstance(arr, list) for x in arr
                if isinstance(x, dict) and x.get("id") in set(tpl_seg["extra_material_refs"])}
    for k, arr in m.items():
        if isinstance(arr, list):
            m[k] = [x for x in arr if not (isinstance(x, dict) and x.get("id") in (old_ids | old_refs))]
    # word timings from forced alignment (align_words.py), mapped through the user's cuts
    words = load(os.path.join(ROOT, "words", f"{cid}.json"))
    placed = sorted((p0, p1, w) for src, w0, w1, w in words for p0, p1 in place(main_segs, src, w0, max(w1, w0 + 0.05)))
    shown = []
    for i, (p0, p1, w) in enumerate(placed):
        if shown and p0 < shown[-1][0] + 0.1: p0 = shown[-1][0] + 0.1    # each word gets at least 0.1s
        p1 = max(p1, p0 + 0.12)
        if i + 1 < len(placed) and placed[i + 1][0] - p1 < 0.25:         # bridge tiny gaps, clear real pauses
            p1 = max(placed[i + 1][0], p0 + 0.1)
        shown.append([p0, p1, w])
    for cur, nxt in zip(shown, shown[1:]): cur[1] = min(cur[1], nxt[0])
    new = []
    for p0, p1, word in shown:
        if p1 - p0 < 0.05: continue
        clean = word.strip('"“”,.:;')
        key = norm(clean) in cfg["keywords"]
        style = copy.deepcopy(style0)
        n = len(clean.encode("utf-16-le")) // 2
        style.update(range=[0, n], size=13.0, bold=True)
        style["fill"] = {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": YELLOW if key else [1.0, 1.0, 1.0]}}}
        style["strokes"] = [{"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}}, "width": 0.12}]
        mat = copy.deepcopy(tpl_mat)
        mat.update(id=uid(), content=json.dumps({"styles": [style], "text": clean}, ensure_ascii=False), font_size=13.0,
                   border_color="#000000", border_width=0.12, text_color="#FFD400" if key else "#FFFFFF")
        m["texts"].append(mat)
        refs = []
        for kind, x in tpl_refs.values():
            y = copy.deepcopy(x); y["id"] = uid(); m[kind].append(y); refs.append(y["id"])
        seg = copy.deepcopy(tpl_seg)
        seg.update(id=uid(), material_id=mat["id"], extra_material_refs=refs,
                   target_timerange={"start": us(p0), "duration": us(p1) - us(p0)})
        new.append(seg)
    cap_track["segments"] = new

    # ---- extra b-roll on the overlay track, only where it's free ----
    over = video_tracks[1]
    tseg = over["segments"][0]
    trefs = {x["id"]: (k, x) for k, arr in m.items() if isinstance(arr, list) for x in arr
             if isinstance(x, dict) and x.get("id") in set(tseg["extra_material_refs"])}
    vtpl = vids[tseg["material_id"]]
    srcinfo = {c["file"][:-4]: c for c in load(os.path.join(ROOT, "clips.json"))}
    busy = [(s["target_timerange"]["start"], s["target_timerange"]["start"] + s["target_timerange"]["duration"]) for s in over["segments"]]
    added = 0
    for t0, t1, src, sin in cfg["broll"]:
        a, b = us(t0), us(t1)
        if any(a < e and b > s for s, e in busy): print("  skip b-roll (overlaps yours):", t0, t1, src); continue
        mat = copy.deepcopy(vtpl)
        mat.update(id=uid(), path=srcinfo[src]["path"].replace("\\", "/"), material_name=f"{src}.MOV",
                   duration=us(srcinfo[src]["dur"]), local_material_id=str(uuid.uuid4()), unique_id=uuid.uuid4().hex)
        m["videos"].append(mat)
        refs = []
        for kind, x in trefs.values():
            y = copy.deepcopy(x); y["id"] = uid(); m[kind].append(y); refs.append(y["id"])
        seg = copy.deepcopy(tseg)
        seg.update(id=uid(), material_id=mat["id"], extra_material_refs=refs, volume=0.0,
                   source_timerange={"start": us(sin), "duration": b - a}, target_timerange={"start": a, "duration": b - a})
        over["segments"].append(seg); busy.append((a, b)); added += 1
    over["segments"].sort(key=lambda s: s["target_timerange"]["start"])

    for p in paths:
        with open(p, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{cid}: {len(new)} one-word captions, {added} b-roll added, wrote {len(paths)} files")


if __name__ == "__main__":
    for cid in sys.argv[1:] or ["approach"]:
        run(cid)
