import av, glob, os, json, sys
root = sys.argv[1]; out = sys.argv[2]
rows = []
for p in sorted(glob.glob(os.path.join(root, "**", "*.MOV"), recursive=True), key=lambda p: os.path.basename(p)):
    with av.open(p) as c:
        v = c.streams.video[0]
        dur = float(c.duration / 1e6)
        meta = dict(c.metadata)
        rot = v.metadata.get("rotate") if v.metadata else None
        rows.append({"file": os.path.basename(p), "folder": os.path.basename(os.path.dirname(p)), "path": p,
                     "dur": round(dur, 1), "w": v.codec_context.width, "h": v.codec_context.height,
                     "fps": float(v.average_rate or 0), "codec": v.codec_context.name,
                     "created": meta.get("creation_time") or meta.get("com.apple.quicktime.creationdate"),
                     "audio": len(c.streams.audio)})
json.dump(rows, open(out, "w"), indent=1)
tot = 0
for r in rows:
    tot += r["dur"]; print(f'{r["file"]} {r["folder"]:10} {r["dur"]:7.1f}s {r["w"]}x{r["h"]} {r["fps"]:.0f}fps {r["codec"]} {r["created"]}')
print("TOTAL min", round(tot/60, 1))
