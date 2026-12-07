"""Voice for the tour: the script to record, a clip pipeline, and a draft voice for timing.

    uv run python scripts/tour_audio.py export          # write docs/tour-voiceover.md (what to record)
    uv run python scripts/tour_audio.py status          # which beats have a clip
    uv run python scripts/tour_audio.py ingest DIR      # clean clips named <beat-id>.mp3|wav|m4a|webm and install them
    uv run python scripts/tour_audio.py elevenlabs      # speak every beat in Gaurav's ElevenLabs voice, then install
    uv run python scripts/tour_audio.py align           # word timings for the following subtitle
    uv run python scripts/tour_audio.py draft           # a placeholder voice (macOS `say`) for checking timing

Clips live in static/tour/audio/ with a manifest.json ({beat: {v, seconds}}). The player reads the
manifest: a beat with a clip plays it and waits for it to end, a beat without one shows its caption
for a timed pause. `?audio=draft` plays static/tour/audio-draft/ instead (local testing only; never
deployed, never committed). Real clips are not committed either: five minutes of clean speech is
enough to clone a voice, so they ship in the Cloud Run image and nowhere else.

ElevenLabs: the key is read from ELEVENLABS_API_KEY in the environment or the git-ignored
.env.local, and is never printed. The voice is ELEVENLABS_VOICE_ID (default: the "Gaurav" clone the
Agentic Harness tour was voiced with) or, failing that, the voice whose name contains "gaurav".
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOUR = ROOT / "static" / "tour" / "tour.json"
AUDIO = ROOT / "static" / "tour" / "audio"
DRAFT = ROOT / "static" / "tour" / "audio-draft"
DOC = ROOT / "docs" / "tour-voiceover.md"
EXTS = (".mp3", ".wav", ".m4a", ".webm", ".aac", ".flac", ".ogg")
# The Gaurav clone the Agentic Harness tour was voiced with (that project's notes, D-181). Check it
# is still on the account; override with ELEVENLABS_VOICE_ID.
DEFAULT_VOICE_ID = "DN4vZODiJl45AFhmdQg7"
DEFAULT_MODEL = (
    "eleven_v4"  # the model the harness clips used; override with ELEVENLABS_MODEL
)
WPS = 2.4  # words a second, for estimates only


def beats() -> list[dict]:
    return json.loads(TOUR.read_text(encoding="utf-8"))["beats"]


def cuts_of(b: dict) -> list[str]:
    return b.get("cuts") or ["highlight", "full"]


def text_hash(text: str, extra: str = "") -> str:
    return hashlib.sha256((text + "|" + extra).encode()).hexdigest()[:12]


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def need(tool: str) -> None:
    if not shutil.which(tool):
        sys.exit(f"{tool} is not installed (brew install ffmpeg)")


def duration(path: Path) -> float:
    out = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ]
    )
    return round(float(out.stdout.strip()), 2)


def load_manifest(d: Path) -> dict:
    p = d / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def save_manifest(d: Path, m: dict) -> None:
    (d / "manifest.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")


# --- export: the script for the narrator ----------------------------------------------------


def cmd_export() -> None:
    bs = beats()
    lines = [
        "# Switchboard tour: voiceover script",
        "",
        "One block per step. Record or generate each as its own clip and name the file after the step id,",
        "for example `03-recipe-guard.mp3`. The tour plays each clip while that step happens and waits for",
        "it to finish, so a clip can be any natural length.",
        "",
        "**Reading notes.** Say *Jev* as written. Say *LLM* as three letters. Say the last line's address",
        'as "gauravlahoti dot dev". Numbers are already spelled out. Keep a calm, plain pace: short',
        "sentences with a small pause between them.",
        "",
    ]
    for cut, label in (
        ("highlight", "Highlight (LinkedIn, under 3 minutes)"),
        ("full", "Full tour (YouTube, under 5 minutes)"),
        ("short", "Short (under 1 minute)"),
    ):
        sel = [b for b in bs if cut in cuts_of(b)]
        words = sum(len(b["say"].split()) for b in sel)
        lines.append(
            f"- **{label}:** {len(sel)} steps, {words} words, about {(words / WPS + 0.5 * len(sel)) / 60:.1f} minutes"
        )
    lines += [
        "",
        "Steps in the Short and the Highlight reuse the same clips, so each line is recorded once.",
        "",
    ]
    for b in bs:
        w = len(b["say"].split())
        lines += [
            f"## {b['id']}",
            f"*{b['title']}* · in: {', '.join(cuts_of(b))} · {w} words, about {w / WPS:.0f} s",
            "",
            f"> {b['say']}",
            "",
        ]
    DOC.parent.mkdir(exist_ok=True)
    DOC.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {DOC.relative_to(ROOT)} ({len(bs)} steps)")


# --- status ---------------------------------------------------------------------------------


def cmd_status() -> None:
    for name, d in (("audio", AUDIO), ("audio-draft", DRAFT)):
        m = load_manifest(d)
        if not m:
            print(f"{name}: no clips")
            continue
        have = [b["id"] for b in beats() if b["id"] in m]
        missing = [b["id"] for b in beats() if b["id"] not in m]
        total = sum(m[i]["seconds"] for i in have)
        print(
            f"{name}: {len(have)}/{len(beats())} clips, {total / 60:.1f} min"
            + (f"  missing: {', '.join(missing)}" if missing else "")
        )


# --- the clip pipeline ----------------------------------------------------------------------

CLEAN = (
    "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,"
    "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08,areverse,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)


def install(
    src: Path,
    dest_dir: Path,
    beat_id: str,
    manifest: dict,
    draft: bool = False,
    note: str = "",
) -> bool:
    """Trim silence, level to -16 LUFS, mono mp3, and record its length."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / f"{beat_id}.mp3"
    r = run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-af",
            CLEAN,
            "-ac",
            "1",
            "-ar",
            "44100",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "3",
            str(out),
        ]
    )
    if r.returncode or not out.is_file():
        print(f"  {beat_id}: ffmpeg failed: {r.stderr.strip()[:160]}")
        return False
    entry = {"v": int(time.time()), "seconds": duration(out)}
    if draft:
        entry["draft"] = True
    if note:
        entry["h"] = note
    manifest[beat_id] = entry
    return True


def cmd_ingest(folder: str) -> None:
    need("ffmpeg")
    src_dir = Path(folder).expanduser()
    ids = [b["id"] for b in beats()]
    m = load_manifest(AUDIO)
    done = 0
    for p in sorted(src_dir.iterdir()):
        if p.suffix.lower() in EXTS and p.stem in ids:
            ok = install(p, AUDIO, p.stem, m)
            print(
                f"  {p.stem}: {'installed, %.1f s' % m[p.stem]['seconds'] if ok else 'FAILED'}"
            )
            done += ok
    for p in sorted(src_dir.iterdir()):
        if p.suffix.lower() in EXTS and p.stem not in ids:
            print(f"  ignored {p.name}: not a step id")
    save_manifest(AUDIO, m)
    print(f"{done} clip(s) installed")
    cmd_status()


# --- the draft voice (placeholder, for timing only) ------------------------------------------


def cmd_draft() -> None:
    need("ffmpeg")
    if not shutil.which("say"):
        sys.exit("`say` is a macOS tool")
    voice = os.environ.get("DRAFT_VOICE", "Aman")
    m: dict = {}
    for b in beats():
        with tempfile.TemporaryDirectory() as td:
            aiff = Path(td) / "x.aiff"
            run(
                [
                    "say",
                    "-v",
                    voice,
                    "-r",
                    "170",
                    "-o",
                    str(aiff),
                    b["say"].replace("gauravlahoti dot dev", "gauravlahoti dot dev"),
                ]
            )
            ok = install(aiff, DRAFT, b["id"], m, draft=True)
            print(
                f"  {b['id']}: {'%.1f s' % m[b['id']]['seconds'] if ok else 'FAILED'}"
            )
    save_manifest(DRAFT, m)
    print(
        f"draft voice ({voice}) written to {DRAFT.relative_to(ROOT)}. Play it with ?audio=draft. It is a placeholder."
    )


# --- ElevenLabs, in Gaurav's voice ------------------------------------------------------------


def secret(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name].strip()
    p = ROOT / ".env.local"
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def cmd_elevenlabs(force: bool) -> None:
    import httpx

    need("ffmpeg")
    key = secret("ELEVENLABS_API_KEY")
    if not key:
        sys.exit(
            "No ELEVENLABS_API_KEY in the environment or .env.local. Add one line, ELEVENLABS_API_KEY=..., then run this again."
        )
    headers = {"xi-api-key": key}
    model = secret("ELEVENLABS_MODEL") or DEFAULT_MODEL
    voice = secret("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE_ID
    with httpx.Client(
        base_url="https://api.elevenlabs.io", headers=headers, timeout=120
    ) as c:
        v = c.get(f"/v1/voices/{voice}")
        if (
            v.status_code != 200
        ):  # the default id may not be on this account: look the voice up by name
            found = [
                x
                for x in c.get("/v1/voices").json().get("voices", [])
                if "gaurav" in x.get("name", "").lower()
            ]
            if not found:
                sys.exit(
                    "No voice with 'gaurav' in its name on this account. Set ELEVENLABS_VOICE_ID."
                )
            voice = found[0]["voice_id"]
            print(f"using the voice named {found[0]['name']!r}")
        m = load_manifest(AUDIO)
        spoken = 0
        for b in beats():
            h = text_hash(b["say"], f"{voice}|{model}")
            if (
                not force
                and m.get(b["id"], {}).get("h") == h
                and (AUDIO / f"{b['id']}.mp3").is_file()
            ):
                print(f"  {b['id']}: unchanged, skipped")
                continue
            r = c.post(
                f"/v1/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                json={
                    "text": b["say"],
                    "model_id": model,
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.8},
                },
            )
            if r.status_code != 200:
                print(f"  {b['id']}: ElevenLabs said {r.status_code}: {r.text[:140]}")
                continue
            with tempfile.TemporaryDirectory() as td:
                raw = Path(td) / "raw.mp3"
                raw.write_bytes(r.content)
                if install(raw, AUDIO, b["id"], m, note=h):
                    spoken += 1
                    print(f"  {b['id']}: {m[b['id']]['seconds']:.1f} s")
        save_manifest(AUDIO, m)
    print(f"{spoken} clip(s) spoken")
    cmd_status()


# --- word timing: for the subtitle that follows the voice ----------------------------------------


def speech_span(path: Path) -> tuple[float, float, list[float]]:
    """(start, end, pauses): where speech begins and ends, and the midpoints of inner pauses."""
    import re

    total = duration(path)
    r = run(
        [
            "ffmpeg",
            "-i",
            str(path),
            "-af",
            "silencedetect=noise=-35dB:d=0.14",
            "-f",
            "null",
            "-",
        ]
    )
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return (
        0.0,
        total,
        [round((a + b) / 2, 2) for a, b in zip(starts, ends) if 0.3 < a < total - 0.3],
    )


def cmd_align() -> None:
    """Estimate when each word is spoken: pauses found in the audio anchor the sentence ends, and the
    words inside a sentence share its time by length. Stored as word end times in the manifest."""
    import re

    need("ffmpeg")
    m = load_manifest(AUDIO)
    for b in beats():
        f = AUDIO / f"{b['id']}.mp3"
        if b["id"] not in m or not f.is_file():
            continue
        text = b.get("text") or b["say"]
        words = text.split()
        _, total, pauses = speech_span(f)
        sent_ends = [i for i, w in enumerate(words) if re.search(r"[.!?]$", w)]
        if not sent_ends or sent_ends[-1] != len(words) - 1:
            sent_ends.append(len(words) - 1)
        # sentence boundaries in time: use a detected pause if there is one near the proportional guess
        weight = [
            len(re.sub(r"\W", "", w))
            + 2
            + (4 if re.search(r"[,;:]$", w) else 0)
            + (9 if re.search(r"[.!?]$", w) else 0)
            for w in words
        ]
        cum = [0.0]
        for w in weight:
            cum.append(cum[-1] + w)
        guess = [cum[i + 1] / cum[-1] * total for i in sent_ends[:-1]]
        bounds, used = [], set()
        for g in guess:
            near = [p for p in pauses if abs(p - g) < 0.18 * total and p not in used]
            if near:
                p = min(near, key=lambda x: abs(x - g))
                used.add(p)
                bounds.append(p)
            else:
                bounds.append(g)
        bounds = sorted(bounds) + [total]
        ends, lo, t0 = [], 0, 0.0
        for k, e in enumerate(sent_ends):
            seg = weight[lo : e + 1]
            tot = sum(seg) or 1
            t1 = bounds[k]
            acc = 0.0
            for w in seg:
                acc += w
                ends.append(round(t0 + (t1 - t0) * acc / tot, 2))
            lo, t0 = e + 1, t1
        m[b["id"]]["w"] = ends
        print(f"  {b['id']}: {len(words)} words over {total:.1f} s")
    save_manifest(AUDIO, m)


def main() -> None:
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
    elif a[0] == "export":
        cmd_export()
    elif a[0] == "status":
        cmd_status()
    elif a[0] == "ingest" and len(a) == 2:
        cmd_ingest(a[1])
    elif a[0] == "draft":
        cmd_draft()
    elif a[0] == "align":
        cmd_align()
    elif a[0] == "elevenlabs":
        cmd_elevenlabs("--force" in a)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
