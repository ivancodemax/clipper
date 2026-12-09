"""Turn CapCut's own auto captions into corrected, one-word-at-a-time English captions.

Timing comes from CapCut (per-word / per-character times it stored when it generated captions).
For each caption line we give the correct English. Words that match what CapCut heard keep CapCut's exact time;
corrected or translated words take the time of the sounds they replace, so they move at her speaking speed.
Replaces CapCut's bilingual caption tracks with one single-word track. Backs the project up first.
Usage: python capcut_autocap.py approach     (CapCut must be closed)
"""
import copy, difflib, json, os, re, shutil, subprocess, sys, time, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRAFTS = os.path.join(os.environ["LOCALAPPDATA"], "CapCut", "User Data", "Projects", "com.lveditor.draft")
YELLOW = [1.0, 0.83, 0.0]
Y_POS = -0.29          # where the user placed captions themselves

CLIPS = {
    "approach": {
        "folder": "Serbina 1. How I approach strangers",
        # correct English for each auto-caption line, in timeline order (CapCut's version in the comment)
        "text": [
            "If you just go up and hand out the flyer",                       # 如果你就上去分那个牌
            "that person will just give you a high five",                     # 那个人就是给你嗨嗨的
            "Because the goal is not wanting somebody to take the flyer",     # okay because angle is not wanting...
            "The goal is to get their number",                                # angle is to get your number
            "get their interest. So market, how are you going to approach?",  # 对一个interson market how how you granul approach
            "So what I will usually do is, I will just greet them",           # ah so what i will usually go is i will just read them all
            "Hello, good morning!",                                           # hello no good morning
            "Do you stay around here?",                                       # um do you stay around here
            "Talk to them, like",                                             # holy damn
            "Hey,",                                                           # 哎哎
            "why are you here?",                                              # 为什么你是在会会会在这里的
            "You live nearby?",                                               # 你是住这里附近
            "Always come to this pasar to buy groceries?",                    # 你是常常来这边芭莎买菜
            "Or here to eat?",                                                # 还是来这边吃饭吗
            "Start a conversation and connect with them first",               # try a conversation and connect...
            "They are more willing to speak to you when you",                 # they are more willing to speak to you when you
            "want to engage them",                                            # one two engage them
            "Then I'll ask,",                                                 # 有点我就会问哦
            "like, hey,",                                                     # 说哎
            "actually I'm not here to buy anything, I just want to ask",      # 其实我没有买东西我只是想要问哦
            "if you move house,",                                             # 你们如果要搬家哦
            "would you want to live somewhere familiar?",                     # 你们会想住在你熟悉的地方吗
            "Or you don't mind moving further out?",                          # 还是你们不接一班奥赛哦这边那哎
            "I'm just doing a survey",                                        # 我只是要做一个设备
            "They will be shocked and worried about this. Say:",              # they will be shot and worry about this one say
            "Don't worry, I'll meet you a second time",                       # don't worry i'll meet you a second time
            "Take the number, say I'll meet you a second time, I explain to you",  # no number said i'll meet you second time...
            "how we should plan this",
            "how we can work your finances",
            "and how we plan this timeline. I will assist you",
            "So you can secure a second appointment",                         # sunny Juke is a q a security of Bremen
        ],
        "keywords": {"goal", "flyer", "number", "interest", "approach", "high", "five", "greet", "conversation", "connect",
                     "engage", "pasar", "familiar", "survey", "shocked", "worried", "second", "appointment", "finances", "assist"},
    },
}


def uid(): return str(uuid.uuid4()).upper()
def norm(w): return re.sub(r"[^a-z0-9']", "", w.lower())


def units_of(mat, seg_start):
    """CapCut's stored word/character times -> [(start_s, end_s, token)] on the timeline."""
    w = mat.get("words") or {}
    out = []
    for a, b, t in zip(w.get("start_time", []), w.get("end_time", []), w.get("text", [])):
        if t.strip():
            out.append((seg_start + a / 1000, seg_start + max(b, a + 40) / 1000, t.strip()))
    return out


def place_words(units, english, seg_end):
    words = english.split()
    sm = difflib.SequenceMatcher(a=[norm(w) for w in words], b=[norm(u[2]) for u in units], autojunk=False)
    times = [None] * len(words)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            times[blk.a + k] = units[blk.b + k][:2]
    # unmatched runs take the time span of the unmatched sounds between the anchors
    anchors = [(-1, -1)] + [(i, j) for blk in sm.get_matching_blocks() for i, j in
                            ((blk.a + k, blk.b + k) for k in range(blk.size))] + [(len(words), len(units))]
    for (i0, j0), (i1, j1) in zip(anchors, anchors[1:]):
        run = list(range(i0 + 1, i1))
        if not run: continue
        gap = units[j0 + 1:j1]
        if gap:
            lo, hi = gap[0][0], gap[-1][1]
        else:                                                       # nothing heard there: squeeze in after the anchor
            lo = units[j0][1] if j0 >= 0 else (units[0][0] if units else 0)
            hi = units[j1][0] if j1 < len(units) else max(lo + 0.15 * len(run), seg_end)
            hi = max(hi, lo + 0.1 * len(run))
        wts = [len(norm(words[i])) + 2 for i in run]
        acc = lo
        for i, wt in zip(run, wts):
            d = (hi - lo) * wt / sum(wts)
            times[i] = (acc, acc + d); acc += d
    return [(a, b, w) for (a, b), w in zip(times, words)]


def run(cid):
    cfg = CLIPS[cid]
    if "capcut.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq CapCut.exe"], capture_output=True, text=True).stdout.lower():
        raise SystemExit("CapCut is running - close it first")
    proj = os.path.join(DRAFTS, cfg["folder"])
    tl = json.load(open(os.path.join(proj, "Timelines", "project.json"), encoding="utf-8"))["main_timeline_id"]
    paths = [os.path.join(proj, "draft_content.json"), os.path.join(proj, "Timelines", tl, "draft_content.json")]
    paths += [p.replace("draft_content.json", "template-2.tmp") for p in list(paths)
              if os.path.exists(p.replace("draft_content.json", "template-2.tmp"))]
    d = json.load(open(paths[1], encoding="utf-8"))
    # timings come from CapCut's auto captions: the live draft, or the backup taken before we replaced them
    src = d if _has_autocaps(d) else json.load(open(os.path.join(_latest_autocap_backup(cid), "draft_content.json"), encoding="utf-8"))
    bdir = os.path.join(ROOT, "capcut_backups", f"{cid}-chunks-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copytree(proj, bdir); print("backup:", bdir)

    stx = {x["id"]: x for x in src["materials"]["texts"]}
    src_subs = [t for t in src["tracks"] if t["type"] == "text" and t["segments"]
                and all(stx[s["material_id"]]["type"] == "subtitle" for s in t["segments"])]
    timed = max(src_subs, key=lambda t: sum(len((stx[s["material_id"]].get("words") or {}).get("text", [])) for s in t["segments"]))
    lines = sorted(timed["segments"], key=lambda s: s["target_timerange"]["start"])
    if len(lines) != len(cfg["text"]):
        raise SystemExit(f"CapCut has {len(lines)} caption lines, expected {len(cfg['text'])} - captions changed, update the text list")
    tpl_seg = copy.deepcopy(src_subs[0]["segments"][0])
    tpl_mat = copy.deepcopy(stx[tpl_seg["material_id"]])
    tpl_refs = [(k, copy.deepcopy(x)) for k, arr in src["materials"].items() if isinstance(arr, list) for x in arr
                if isinstance(x, dict) and x.get("id") in set(tpl_seg["extra_material_refs"])]

    # words with CapCut timing, then chunks of 3-4 words that never run past the line (or into the next chunk)
    chunks = []
    for seg, english in zip(lines, cfg["text"]):
        s0 = seg["target_timerange"]["start"] / 1e6
        s1 = s0 + seg["target_timerange"]["duration"] / 1e6
        words = [(min(max(a, s0), s1 - 0.08), min(b, s1), w) for a, b, w in place_words(units_of(stx[seg["material_id"]], s0), english, s1)]
        for grp in split_chunks(words):
            chunks.append([grp[0][0], min(grp[-1][1], s1), grp])
    for i, cur in enumerate(chunks):
        nxt = chunks[i + 1][0] if i + 1 < len(chunks) else cur[1] + 0.3
        if nxt - cur[1] < 0.15: cur[1] = nxt                  # bridge a tiny gap; real pauses stay empty
        if cur[1] - cur[0] < 0.5: cur[1] = min(nxt, cur[1] + 0.3)   # let a quick piece be readable, into silence only
        cur[1] = min(cur[1], nxt)

    m = d["materials"]
    tx = {x["id"]: x for x in m["texts"]}
    sub_tracks = [t for t in d["tracks"] if t["type"] == "text" and t["segments"]
                  and all(tx[s["material_id"]]["type"] == "subtitle" for s in t["segments"])]
    old_segs = [s for t in sub_tracks for s in t["segments"]]
    gone = {s["material_id"] for s in old_segs} | {r for s in old_segs for r in s["extra_material_refs"]}
    for k, arr in m.items():
        if isinstance(arr, list): m[k] = [x for x in arr if not (isinstance(x, dict) and x.get("id") in gone)]
    keep_track = sub_tracks[0]
    d["tracks"] = [t for t in d["tracks"] if t is keep_track or t not in sub_tracks]
    style0 = json.loads(tpl_mat["content"])["styles"][0]
    new = []
    for a, b, grp in chunks:
        if b - a < 0.1: continue
        styles, text = [], ""
        for i, (_, _, w) in enumerate(grp):
            clean = w.strip('",.:;') if i == len(grp) - 1 else w.strip('"')
            piece = (" " if text else "") + clean
            lo = len(text.encode("utf-16-le")) // 2
            text += piece
            hi = len(text.encode("utf-16-le")) // 2
            st = copy.deepcopy(style0)
            st.update(range=[lo, hi], size=SIZE, bold=True)
            col = YELLOW if norm(clean) in cfg["keywords"] else [1.0, 1.0, 1.0]
            st["fill"] = {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": col}}}
            st["strokes"] = [{"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}}, "width": 0.1}]
            styles.append(st)
        mat = copy.deepcopy(tpl_mat)
        mat.update(id=uid(), content=json.dumps({"styles": styles, "text": text}, ensure_ascii=False), font_size=SIZE,
                   words={"start_time": [], "end_time": [], "text": []}, current_words={"start_time": [], "end_time": [], "text": []},
                   text_color="#FFFFFF", border_color="#000000", border_width=0.1, line_max_width=0.82)
        m["texts"].append(mat)
        refs = []
        for k, x in tpl_refs:
            y = copy.deepcopy(x); y["id"] = uid(); m.setdefault(k, []).append(y); refs.append(y["id"])
        seg = copy.deepcopy(tpl_seg)
        seg.update(id=uid(), material_id=mat["id"], extra_material_refs=refs,
                   target_timerange={"start": int(round(a * 1e6)), "duration": int(round(b * 1e6)) - int(round(a * 1e6))})
        seg["clip"]["transform"]["y"] = Y_POS
        new.append(seg)
    keep_track["segments"] = new
    for p in paths:
        with open(p, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{cid}: {len(new)} captions of up to {MAX_WORDS} words from CapCut's timing, wrote {len(paths)} files")
    return chunks


SIZE = 9.0
MAX_WORDS, MAX_CHARS = 4, 24


def split_chunks(words):
    """Split at sentence ends first, then into evenly sized pieces of at most 4 words (11 -> 4,4,3), each short enough to fit."""
    sents, cur = [], []
    for w in words:
        cur.append(w)
        if w[2][-1:] in ".?!": sents.append(cur); cur = []
    if cur: sents.append(cur)
    if len(sents) > 1: return [g for snt in sents for g in split_chunks(snt)]
    n = len(words)
    k = max(1, -(-n // MAX_WORDS))
    while True:
        sizes = [n // k + (1 if i < n % k else 0) for i in range(k)]
        out, i = [], 0
        for sz in sizes:
            out.append(words[i:i + sz]); i += sz
        if all(len(" ".join(w[2] for w in g)) <= MAX_CHARS for g in out) or k >= n: return out
        k += 1


def _has_autocaps(d):
    tx = {x["id"]: x for x in d["materials"]["texts"]}
    return any((tx[s["material_id"]].get("words") or {}).get("text") for t in d["tracks"] if t["type"] == "text" for s in t["segments"])


def _latest_autocap_backup(cid):
    import glob
    for b in sorted(glob.glob(os.path.join(ROOT, "capcut_backups", f"{cid}-*")), reverse=True):
        try:
            if _has_autocaps(json.load(open(os.path.join(b, "draft_content.json"), encoding="utf-8"))): return b
        except (OSError, ValueError): pass
    raise SystemExit("no CapCut auto captions found - run Auto captions in CapCut first")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for cid in sys.argv[1:] or ["approach"]:
        run(cid)
