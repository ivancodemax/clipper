"""Render one clip plan into a 1080x1920 TikTok-ready MP4 + English .srt (rough cut for CapCut).

Originals are only ever read. Output goes to serbina-clipper/output/<id>/.
Usage:  python render.py <clip id> [<clip id> ...]     (or "all")
        add --burn to also write <id>_captioned.mp4 with the captions burned in.
"""
import json, os, subprocess, sys, tempfile, shutil
import imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "output")
FPS = 30


def sources():
    return {c["file"][:-4]: c for c in json.load(open(os.path.join(ROOT, "clips.json")))}


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def timeline(plan):
    """Captions moved from source time onto the output timeline, clipped to each segment."""
    rows, t = [], 0.0
    for seg in plan["segments"]:
        dur = seg["out"] - seg["in"]
        for a, b, text in seg.get("captions", []):
            a2, b2 = max(a, seg["in"]), min(b, seg["out"])
            if b2 - a2 > 0.05 and text.strip():
                rows.append((t + a2 - seg["in"], t + b2 - seg["in"], text.strip()))
        t += dur
    return rows, t


HOOK_DUR = 3.5


def overlay_rows(plan):
    """Hook text for the first seconds, then each segment's labels, all on the output timeline."""
    hook_dur = plan.get("hook_dur", HOOK_DUR) if plan.get("hook", "").strip() else 0
    rows = [(0.0, hook_dur, "Hook", plan["hook"].strip())] if hook_dur else []
    t = 0.0
    for seg in plan["segments"]:
        for kind, style in (("labels", "Label"), ("texts", "End")):
            for a, b, text in seg.get(kind, []):
                a2, b2 = t + max(a, seg["in"]) - seg["in"], t + min(b, seg["out"]) - seg["in"]
                a2 = max(a2, hook_dur)
                if b2 - a2 > 0.3 and text.strip():
                    rows.append((a2, b2, style, text.strip()))
        t += seg["out"] - seg["in"]
    return rows


def ass_time(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def write_ass(rows, path):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,Arial,74,&H00FFFFFF,&H00FFFFFF,&H18000000,&H00000000,-1,0,0,0,100,100,0,0,3,22,0,8,110,110,250,1
Style: End,Arial,80,&H00FFFFFF,&H00FFFFFF,&H18000000,&H00000000,-1,0,0,0,100,100,0,0,3,24,0,5,110,110,0,1
Style: Label,Arial,54,&H00FFFFFF,&H00FFFFFF,&H105C6F1F,&H00000000,-1,0,0,0,100,100,0,0,3,16,0,8,120,120,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(head)
        for a, b, style, text in rows:
            text = text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")
            fade = "{\\fad(150,150)}"
            f.write(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},{style},,0,0,0,,{fade}{text}\n")


def write_srt(rows, path):
    with open(path, "w", encoding="utf-8") as f:
        for i, (a, b, text) in enumerate(rows, 1):
            f.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n\n")


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])


def render(plan, burn=False, progress=lambda msg, frac: None):
    src = sources()
    dst_dir = os.path.join(OUT, plan["id"]); os.makedirs(dst_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="serbina_", dir=OUT)
    try:
        parts, n = [], len(plan["segments"])
        for i, seg in enumerate(plan["segments"]):
            progress(f"Cutting segment {i + 1}/{n} ({seg['src']} {seg['in']:.1f}-{seg['out']:.1f}s)", i / (n + 1))
            dur = round(seg["out"] - seg["in"], 3)
            if dur <= 0: raise ValueError(f"segment {i + 1}: out must be after in")
            part = os.path.join(tmp, f"p{i:03d}.mp4")
            fade = min(0.04, dur / 4)
            norm = f"scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps={FPS},setsar=1,format=yuv420p"
            inputs = ["-ss", f"{seg['in']:.3f}", "-t", f"{dur:.3f}", "-i", src[seg["src"]]["path"]]
            graph, last = [f"[0:v]{norm}[v0]"], "v0"
            # b-roll cutaways: [t0, t1, src, src_in] in this segment's source time; picture swaps, audio stays on the speaker
            for k, (t0, t1, bsrc, bin_) in enumerate(seg.get("broll", []), 1):
                a, b = max(t0, seg["in"]) - seg["in"], min(t1, seg["out"]) - seg["in"]
                if b - a < 0.2: continue
                inputs += ["-ss", f"{bin_:.3f}", "-t", f"{b - a:.3f}", "-i", src[bsrc]["path"]]
                graph.append(f"[{len(inputs) // 6 - 1}:v]{norm},setpts=PTS-STARTPTS+{a:.3f}/TB[b{k}]")
                graph.append(f"[{last}][b{k}]overlay=enable='between(t,{a:.3f},{b:.3f})':eof_action=pass[v{k}]")
                last = f"v{k}"
            run([FF, "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph),
                 "-map", f"[{last}]", "-map", "0:a:0", "-t", f"{dur:.3f}",
                 "-af", f"aresample=48000,afade=t=in:d={fade},afade=t=out:st={dur - fade:.3f}:d={fade}",
                 "-ac", "2", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", part])
            parts.append(part)
        progress("Joining segments", n / (n + 1))
        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for p in parts: f.write(f"file '{p.replace(os.sep, '/')}'\n")
        mp4 = os.path.join(dst_dir, f"{plan['id']}.mp4")
        overlays = overlay_rows(plan)
        if overlays:
            raw = os.path.join(tmp, "raw.mp4")
            run([FF, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", raw])
            progress("Adding on-screen text", 0.93)
            write_ass(overlays, os.path.join(tmp, "overlays.ass"))
            r = subprocess.run([FF, "-v", "error", "-y", "-i", raw, "-vf", "ass=overlays.ass", "-c:v", "libx264", "-preset", "medium",
                                "-crf", "18", "-c:a", "copy", "-movflags", "+faststart", mp4],
                               cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode != 0: raise RuntimeError(r.stderr[-1500:])
        else:
            run([FF, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", mp4])
        rows, total = timeline(plan)
        srt = os.path.join(dst_dir, f"{plan['id']}.srt")
        write_srt(rows, srt)
        files = [mp4, srt]
        if burn:
            progress("Burning in captions", 0.97)
            cap = os.path.join(dst_dir, f"{plan['id']}_captioned.mp4")
            # subtitles filter path: relative + forward slashes avoids Windows drive-colon escaping
            style = "FontName=Arial,FontSize=13,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2.2,Shadow=0,Alignment=2,MarginV=75,MarginL=50,MarginR=50"
            r = subprocess.run([FF, "-v", "error", "-y", "-i", mp4, "-vf", f"subtitles={plan['id']}.srt:force_style='{style}'",
                                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "copy", "-movflags", "+faststart", cap],
                               cwd=dst_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode != 0: raise RuntimeError(r.stderr[-1500:])
            files.append(cap)
        progress("Done", 1.0)
        return {"files": [os.path.relpath(f, OUT).replace(os.sep, "/") for f in files], "duration": round(total, 1)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    burn = "--burn" in sys.argv
    plans = {p["id"]: p for p in json.load(open(os.path.join(ROOT, "plans.json"), encoding="utf-8"))["clips"]}
    for cid in (list(plans) if args in ([], ["all"]) else args):
        res = render(plans[cid], burn=burn, progress=lambda m, f: print(f"  [{cid}] {m}", flush=True))
        print(cid, res, flush=True)
