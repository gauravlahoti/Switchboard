"""Voiced MP4 of the decision-models animation.

Each caption beat of make_gif.render() is stretched to last as long as its narration
clip (assets/voice/<name>.mp3, listed in CLIPS), so the animation follows the voice at a natural pace.
Run: uv run --with pillow python social/decision-models/make_video.py
"""
import subprocess
import sys
from pathlib import Path

import make_gif as g

HERE = Path(__file__).parent
VOICE = HERE / "assets" / "voice"
OUT = HERE / "out" / "decision-models-light-voiced.mp4"
FPS = 30
LEAD = 0.8       # seconds before the first line starts
GAP = 0.7        # pause between lines
TAIL = 2.5       # hold on the last frame after the final line
END_ANIM = 1.5   # animation seconds allowed for the last beat's own motion

# one clip per caption in make_gif.CAPTIONS, in order
CLIPS = ["1", "2", "types", "noul", "choice", "score", "box", "3", "limits_jev", "limits_gem", "4", "5", "6", "7"]
# a longer pause before these clips, so the question-type and limits sections read as their own parts
PAUSE_BEFORE = {"types": 1.2, "3": 1.2, "limits_jev": 1.2, "4": 1.2}
assert len(CLIPS) == len(g.CAPTIONS), "every caption needs a narration clip"


def dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout)


clips = [VOICE / f"{name}.mp3" for name in CLIPS]
lens = [dur(c) for c in clips]
starts, v = [], LEAD
for i, (name, n) in enumerate(zip(CLIPS, lens)):
    if i:
        v += PAUSE_BEFORE.get(name, GAP)
    starts.append(v)
    v += n
total = starts[-1] + lens[-1] + TAIL

# anchors: (video seconds, animation seconds). Each caption's animation start lands on its line.
anchors = [(0.0, 0.0)] + [(s, cap[0]) for s, cap in zip(starts, g.CAPTIONS)]
anchors.append((starts[-1] + END_ANIM, g.T_END))
anchors.append((total, g.T_END))


def anim_time(v: float) -> float:
    for (v0, a0), (v1, a1) in zip(anchors, anchors[1:]):
        if v <= v1:
            return a0 + (a1 - a0) * (v - v0) / (v1 - v0) if v1 > v0 else a1
    return g.T_END


cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1200x760",
       "-r", str(FPS), "-i", "-"]
for c in clips:
    cmd += ["-i", str(c)]
delays = ";".join(f"[{i + 1}:a]adelay={int(s * 1000)}|{int(s * 1000)}[a{i}]" for i, s in enumerate(starts))
mix = "".join(f"[a{i}]" for i in range(len(clips))) + f"amix=inputs={len(clips)}:normalize=0,apad[aout]"
cmd += ["-filter_complex", f"{delays};{mix}", "-map", "0:v", "-map", "[aout]", "-t", f"{total:.3f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(OUT)]
p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
cache: dict[float, bytes] = {}
for f in range(int(total * FPS)):
    t = round(anim_time(f / FPS), 3)
    if t not in cache:
        cache = {t: g.render(t).convert("RGB").tobytes()} if t >= g.T_END else {**cache, t: g.render(t).convert("RGB").tobytes()}
    p.stdin.write(cache[t])
p.stdin.close()
p.wait()
print(f"{total:.1f}s -> {OUT}", [f"{s:.1f}" for s in starts], file=sys.stderr)
