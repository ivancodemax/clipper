"""Forced alignment: find exactly when each caption word is spoken, for fast one-word captions.

English lines: the words she actually says are aligned to the audio (Whisper small, known text -> DTW word times).
Mandarin lines: the Mandarin is aligned character by character; each English phrase is spread over the
characters of the Mandarin phrase it translates, so the English words move at her speaking speed.
Words starting with "~" are aligned (helps accuracy) but not shown.
Writes serbina-clipper/words/<clip>.json : [[src, start, end, word], ...] in source time.
Usage: python align_words.py approach
"""
import glob, json, os, re, sys
import av, numpy as np

os.environ.setdefault("HF_HUB_OFFLINE", "1")
from faster_whisper import WhisperModel
from faster_whisper.tokenizer import Tokenizer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 16000

LINES = {
    "approach": [
        # English: (src, from, to, "en", spoken words)
        ("IMG_7305", 8.8, 13.6, "en", "~Okay, because the goal is not wanting somebody to take the flyer"),
        ("IMG_7305", 14.2, 17.7, "en", "The goal is to get their number, ~dui get their interest"),
        ("IMG_7305", 17.7, 20.37, "en", "So market, how are you going to approach?"),
        # Mandarin: (src, from, to, "zh", [(mandarin phrase, english phrase), ...])
        ("IMG_7305", 20.37, 23.5, "zh", [("如果你要去分那個 flyer", "If you just go hand out the flyer"),
                                           ("那個人要給你 high five", "that person will give you a high five")]),
        ("IMG_7305", 24.0, 27.1, "en", "So what I will usually do is, I will just greet them"),
        ("IMG_7305", 27.1, 31.3, "en", "Hello, good morning, do you stay around here?"),
        ("IMG_7306", 0.0, 1.3, "zh", [("跟他們講 like", "Talk to them, like")]),
        ("IMG_7306", 1.3, 3.2, "zh", [("為什麼你會在這裡", "Why are you here?")]),
        ("IMG_7306", 3.2, 4.5, "zh", [("你是住這裡附近", "You live nearby?")]),
        ("IMG_7306", 4.5, 6.6, "zh", [("你是常常來這邊", "You always come here"), ("巴剎買菜", "to the pasar for groceries?")]),
        ("IMG_7306", 6.6, 7.85, "zh", [("還是來這邊吃飯嗎", "Or here to eat?")]),
        ("IMG_7306", 7.85, 10.6, "en", "Start a conversation and connect with them first"),
        ("IMG_7306", 10.7, 12.78, "en", "They are more willing to speak to you"),
        ("IMG_7306", 12.78, 15.2, "en", "when you want to engage them"),
        ("IMG_7307", 13.4, 16.66, "zh", [("然後我就會問", "Then I'll ask:"), ("其實今天我沒有要買東西", "actually, I'm not here to buy anything today"),
                                           ("我只是想要問", "I just want to ask")]),
        ("IMG_7307", 16.66, 22.1, "zh", [("你們如果要搬家", "if you move house,"), ("你們會想住在你熟悉的地方嗎", "would you want to live somewhere familiar?")]),
        ("IMG_7307", 22.1, 26.6, "zh", [("還是你們不介意搬 outside 這邊", "Or you don't mind moving further out?"),
                                          ("我只是要做一個 survey", "I'm just doing a survey")]),
        ("IMG_7323", 0.0, 4.0, "en", "They will be shocked and worried about this, but I say don't worry, I'll meet you a second time"),
        ("IMG_7323", 4.0, 10.0, "en", "Take the number, say I'll meet you a second time, explain to you how we should plan this, how we can work your"),
        ("IMG_7323", 10.0, 15.4, "en", "finances and how we plan this timeline. I will assist you. So you can secure a second appointment"),
    ],
}

_audio = {}


def audio(src):
    if src not in _audio:
        path = next(c["path"] for c in json.load(open(os.path.join(ROOT, "clips.json"))) if c["file"][:-4] == src)
        c = av.open(path)
        r = av.AudioResampler(format="s16", layout="mono", rate=SR)
        _audio[src] = np.concatenate([f.to_ndarray().ravel() for fr in c.decode(audio=0) for f in r.resample(fr)]).astype(np.float32) / 32768
    return _audio[src]


def align(model, src, a, b, text, lang):
    """Known text -> [(start, end, word)] in source time."""
    a0 = max(0.0, a - 0.25)
    x = audio(src)[int(a0 * SR):int((b + 0.25) * SR)]
    feats = model.feature_extractor(x)
    n = feats.shape[-1]
    feats = np.pad(feats, ((0, 0), (0, max(0, 3000 - n))))[:, :3000]
    enc = model.encode(feats)
    tok = Tokenizer(model.hf_tokenizer, True, task="transcribe", language=lang)
    ids = tok.encode((" " if lang == "en" else "") + text.strip())
    res = model.find_alignment(tok, [ids], enc, n)[0]
    return [(a0 + w["start"], a0 + w["end"], w["word"]) for w in res if re.search(r"[\w~]", w["word"])]


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def zh_units(words):
    """Split aligned zh 'words' into units: each Chinese char, or a whole English word."""
    out = []
    for s, e, w in words:
        parts = re.findall(r"[A-Za-z']+|[一-鿿]", w)
        if not parts: continue
        step = (e - s) / len(parts)
        out += [(s + i * step, s + (i + 1) * step, p) for i, p in enumerate(parts)]
    return out


def spread(units, english):
    """English words over the time she spends on the Mandarin phrase, at an even pace weighted by word length,
    pinned to shared English words she actually says (flyer, high five, survey...)."""
    eng = english.split()
    if not units or not eng: return []
    t_start, t_end = units[0][0], units[-1][1]
    pins, used = {}, set()
    for i, w in enumerate(eng):
        for j, u in enumerate(units):
            if j not in used and norm(u[2]) and norm(u[2]) == norm(w):
                pins[i] = u[0]; used.add(j); break
    marks = [(-1, t_start)] + sorted(pins.items()) + [(len(eng), t_end)]
    starts = [None] * len(eng)
    for (i0, t0), (i1, t1) in zip(marks, marks[1:]):
        if 0 <= i0 < len(eng): starts[i0] = t0
        run = list(range(i0 + 1, i1))
        if not run: continue
        lo = t0 if i0 < 0 else t0 + 0.12
        wts = [len(norm(eng[i])) + 2 for i in run]
        span = max(t1 - lo, 0.1 * len(run))
        acc = lo
        for i, wt in zip(run, wts):
            starts[i] = acc; acc += span * wt / sum(wts)
    ends = starts[1:] + [t_end]
    return [(s, max(e, s + 0.1), w) for s, e, w in zip(starts, ends, eng)]


def envelope(src):
    """10 ms loudness (dB) and a voiced/silent mask against a rolling noise floor."""
    x = audio(src)
    hop = SR // 100
    e = np.sqrt(np.convolve(x ** 2, np.ones(hop * 2) / (hop * 2), "same")[::hop]) + 1e-6
    db = 20 * np.log10(e)
    floor = np.array([np.percentile(db[max(0, i - 150):i + 150], 20) for i in range(0, len(db), 25)])
    floor = np.repeat(floor, 25)[:len(db)]
    return db > floor + 9


def snap(rows):
    """Start each word when her voice starts, end it when her voice stops (no captions in pauses)."""
    out = []
    for src, s, e, w in rows:
        v = envelope_cache.setdefault(src, envelope(src))
        i0, i1 = int(s * 100), max(int(e * 100), int(s * 100) + 1)
        if not v[i0:i0 + 3].any():                       # starts in silence: move to first voiced frame
            nxt = np.flatnonzero(v[i0:min(i0 + 45, i1 + 20)])
            if len(nxt): s = (i0 + nxt[0]) / 100
        i0 = int(s * 100)
        if e > s and not v[max(i1 - 3, i0):i1].any():   # ends in silence: pull back to last voiced frame
            last = np.flatnonzero(v[i0:i1])
            if len(last): e = (i0 + last[-1]) / 100 + 0.06
        out.append([src, round(s, 3), round(max(e, s), 3), w])
    return out


envelope_cache = {}


def main(cid):
    small = glob.glob(os.path.expanduser("~/.cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots/*"))[0]
    model = WhisperModel(small, device="cpu", compute_type="int8")
    rows = []
    for src, a, b, lang, text in LINES[cid]:
        if lang == "en":
            got = align(model, src, a, b, text, "en")
            spoken = text.split()
            if len(got) != len(spoken): print("  word count mismatch", src, a, len(got), len(spoken))
            for (s, e, _), w in zip(got, spoken):
                if not w.startswith("~"): rows.append([src, round(s, 3), round(e, 3), w])
        else:
            zh = "".join(p for p, _ in text).replace(" ", " ")
            units = zh_units(align(model, src, a, b, " ".join(p for p, _ in text), "zh"))
            k = 0
            for phrase, english in text:
                n = len(re.findall(r"[A-Za-z']+|[一-鿿]", phrase))
                rows += [[src, round(s, 3), round(e, 3), w] for s, e, w in spread(units[k:k + n], english)]
                k += n
    rows = snap(rows)
    os.makedirs(os.path.join(ROOT, "words"), exist_ok=True)
    out = os.path.join(ROOT, "words", f"{cid}.json")
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{cid}: {len(rows)} words -> {out}")
    return rows


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for cid in sys.argv[1:] or ["approach"]:
        main(cid)
