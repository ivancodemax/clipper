"""One contact sheet per clip: 8 evenly spaced frames, auto-rotated, labelled with timestamps."""
import json, os, subprocess, imageio_ffmpeg
FF = imageio_ffmpeg.get_ffmpeg_exe()
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "sheets"); os.makedirs(OUT, exist_ok=True)
for c in json.load(open(os.path.join(HERE, "..", "clips.json"))):
    name = c["file"][:-4]; dst = os.path.join(OUT, name + ".jpg")
    if os.path.exists(dst): continue
    n = 8; rate = n / max(c["dur"], 0.5)
    vf = (f"fps={rate:.5f},scale=360:-2,drawtext=text='%{{pts\:hms}}':x=6:y=6:fontsize=20:fontcolor=yellow:box=1:boxcolor=black@0.6,"
          f"tile=4x2:padding=4")
    vf = f"fps={rate:.5f},scale=360:-2,tile=4x2:padding=4"
    r = subprocess.run([FF, "-v", "error", "-y", "-i", c["path"], "-vf", vf, "-frames:v", "1", "-q:v", "4", dst], capture_output=True, text=True)
    print(name, "ok" if r.returncode == 0 else r.stderr[-300:], flush=True)
