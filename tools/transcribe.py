"""Transcribe every Serbina clip twice (forced English and forced Mandarin) into ../transcripts_v2.
Auto-detect mislabels Singapore English as Malay, so we never let Whisper pick freely."""
import json, os, time
from faster_whisper import WhisperModel
import av, numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "transcripts_v2"); os.makedirs(OUT, exist_ok=True)
clips = json.load(open(os.path.join(HERE, "..", "clips.json")))
def load_audio(path):
    chunks = []
    with av.open(path, mode="r") as c:
        rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in c.decode(audio=0):
            for f in rs.resample(frame): chunks.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None): chunks.append(f.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype(np.float32) / 32768.0
def ts(s): return f"{int(s//60):02d}:{s%60:05.2f}"
model = WhisperModel(os.environ.get("WHISPER_MODEL", "large-v3-turbo"), device="cpu", compute_type="int8", cpu_threads=12)
for c in sorted(clips, key=lambda c: c["file"]):
    name = c["file"][:-4]; dst = os.path.join(OUT, name + ".json")
    if os.path.exists(dst): continue
    t0 = time.time(); audio = load_audio(c["path"])
    _, _, probs = model.detect_language(audio)
    p = dict(probs); res = {"clip": name, "duration": c["dur"], "p_en": round(p.get("en", 0), 3), "p_zh": round(p.get("zh", 0), 3)}
    for lang in ("en", "zh"):
        segs, _ = model.transcribe(audio, language=lang, vad_filter=True, beam_size=5, word_timestamps=True, condition_on_previous_text=False)
        res[lang] = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                      "words": [[round(w.start, 2), round(w.end, 2), w.word] for w in (s.words or [])]} for s in segs]
    json.dump(res, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, name + ".txt"), "w", encoding="utf-8") as f:
        f.write(f"# {name} dur={ts(c['dur'])} p_en={res['p_en']} p_zh={res['p_zh']}\n")
        for lang in ("en", "zh"):
            f.write(f"## {lang}\n")
            for r in res[lang]: f.write(f"[{ts(r['start'])}-{ts(r['end'])}] {r['text']}\n")
    print(f"{name} en={res['p_en']} zh={res['p_zh']} {time.time()-t0:.0f}s", flush=True)
print("ALL DONE", flush=True)
