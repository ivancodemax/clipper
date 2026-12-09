"""Small H.264 previews (540x960, 30fps) of every clip so the browser can scrub them; originals untouched."""
import json, os, subprocess, imageio_ffmpeg
FF = imageio_ffmpeg.get_ffmpeg_exe()
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "proxies"); os.makedirs(OUT, exist_ok=True)
for c in json.load(open(os.path.join(HERE, "..", "clips.json"))):
    dst = os.path.join(OUT, c["file"][:-4] + ".mp4")
    if os.path.exists(dst): continue
    tmp = dst + ".part.mp4"
    r = subprocess.run([FF, "-v", "error", "-y", "-i", c["path"], "-vf", "scale=540:960:force_original_aspect_ratio=decrease,fps=30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-g", "15", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", tmp], capture_output=True, text=True)
    if r.returncode == 0: os.replace(tmp, dst)
    print(c["file"], "ok" if r.returncode == 0 else r.stderr[-300:], flush=True)
print("ALL DONE", flush=True)
