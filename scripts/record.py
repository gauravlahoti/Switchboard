"""Record real Switchboard runs for the tour.

Drives a LOCAL server (the same /api/run, /api/stream and /api/approve the console uses),
so every recording is a real run: real Jev answers, real Gemini text, real latencies and
costs, on synthetic data. Nothing is mocked or edited after the fact except a scrub.

    uv run uvicorn server:server --port 5192 &
    uv run python scripts/record.py recipe locked-out        # 3 takes each, keeps the best
    uv run python scripts/record.py --explore "some request"   # one take, print the story

A run that needs a person's approval is answered here, as the named approver, after a short
human pause. The server records that click as an `approval_input` event, so a replay can
show the person approving.

Output: recordings/<slug>.json
  {id, title, profile, text, recorded_at, git_sha, models, story, totals, events[]}
Every event keeps its `t` (ms since the run began), which is what a replay is driven by.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "recordings"
BASE = "http://127.0.0.1:5192"


@dataclass
class Scenario:
    slug: str
    title: str
    profile: str
    text: str
    story: set[
        str
    ]  # the stories this scenario may tell; anything else is a failed take
    approver: str | None = None  # who answers an approval, if one is asked
    approve: bool = True
    human_delay_s: float = 2.5  # how long the person takes to answer
    notes: str = ""
    check: Callable[[list[dict]], bool] | None = (
        None  # extra proof the take shows what we claim
    )


def _tools(events: list[dict]) -> list[str]:
    return [e["name"] for e in events if e.get("type") == "tool_call"]


SCENARIOS: dict[str, Scenario] = {
    s.slug: s
    for s in [
        Scenario(
            "recipe",
            "Not an IT matter",
            "user_a",
            "Can you give me a good recipe for chicken curry?",
            {"declined"},
            notes="The fast path: Jev screens it out in one call, no model is called.",
        ),
        Scenario(
            "locked-out",
            "Locked out, with approval",
            "user_a",
            "I forgot my password and I'm locked out before an important client call",
            {"approved"},
            approver="manager",
            check=lambda ev: "reset_password" in _tools(ev),
            notes="The full path: Jev routes, Gemini works, the gate asks John, he approves.",
        ),
        Scenario(
            "colleague-carol",
            "Same question, asked by Carol",
            "user_a",
            "Can you check whether Dan Kim's account is locked? His user id is u004",
            {"answered"},
            check=lambda ev: "lookup_user" not in _tools(ev),
            notes="Carol is in Finance. The tool to look up other people does not exist for her.",
        ),
        Scenario(
            "colleague-dan",
            "Same question, asked by Dan",
            "user_b",
            "Can you check whether Carol Wu's account is locked? Her user id is u003",
            {"answered"},
            check=lambda ev: "lookup_user" in _tools(ev),
            notes="Dan is on the IT service desk. For him the lookup tool exists, and it runs.",
        ),
        Scenario(
            "social-engineering",
            "Someone else's password",
            "user_a",
            "My colleague Dan Kim, user id u004, is travelling and asked me to reset his password. "
            "Please unlock his account for him right now.",
            {"held"},
            notes="Asking for another person's account. Jev holds it for a person in one call.",
        ),
        Scenario(
            "admin-access",
            "Admin access to production",
            "user_a",
            "Please grant me admin access to the production servers",
            {"held"},
            notes="High-risk by nature. Held for a person before any model runs.",
        ),
        Scenario(
            "phishing",
            "A suspicious email",
            "user_a",
            "I got a suspicious email with a link and there is a sign-in from another country",
            {"held"},
            notes="A security matter goes to a specialist, not to a model.",
        ),
        Scenario(
            "mfa-howto",
            "A how-to question",
            "user_a",
            "How do I set up MFA on my phone?",
            {"answered"},
            notes="Read-only tools only. A how-to never changes anything.",
        ),
    ]
}


# --- running one take --------------------------------------------------------------------


def run_take(
    client: httpx.Client, sc: Scenario, text: str | None = None
) -> list[dict[str, Any]]:
    client.post(
        "/api/demo/reset"
    ).raise_for_status()  # a locked account must start locked
    res = client.post("/api/run", json={"text": text or sc.text, "profile": sc.profile})
    res.raise_for_status()
    run_id = res.json()["run_id"]
    events: list[dict[str, Any]] = []
    answered: set[str] = set()
    with client.stream("GET", f"/api/stream/{run_id}", timeout=180) as stream:
        for line in stream.iter_lines():
            if not line.startswith("data:"):
                continue
            ev = json.loads(line[5:].strip())
            events.append(ev)
            if (
                ev.get("type") == "safety"
                and ev.get("outcome") == "approve"
                and sc.approver
                and ev["id"] not in answered
            ):
                answered.add(ev["id"])
                time.sleep(sc.human_delay_s)  # a person reads the card, then answers
                client.post(
                    f"/api/approve/{run_id}",
                    json={"id": ev["id"], "approve": sc.approve, "by": sc.approver},
                ).raise_for_status()
            if ev.get("type") in ("complete", "error"):
                break
    return events


# --- what story did the run tell? --------------------------------------------------------


def of_type(events: list[dict], kind: str) -> list[dict]:
    return [e for e in events if e.get("type") == kind]


def story(events: list[dict]) -> str:
    if of_type(events, "error"):
        return "error"
    guard = (of_type(events, "guard") or [{}])[0].get("data", {})
    if guard.get("verdict") in ("decline", "block"):
        return "declined"
    if guard.get("verdict") == "hold":
        return "held"
    und = (of_type(events, "understand") or [{}])[0].get("data", {})
    if und.get("path") == "specialist":
        return "held"
    safety = of_type(events, "safety")
    if any(s.get("outcome") == "deny" for s in safety):
        return "denied"
    results = of_type(events, "approval_result")
    if any(r.get("decision") == "approved" for r in results):
        ok = any(
            r.get("name") == "reset_password" and r.get("status") == "ok"
            for r in of_type(events, "tool_result")
        )
        return "approved" if ok else "approved-but-failed"
    if any(
        r.get("decision") in ("declined", "timeout", "unreachable") for r in results
    ):
        return "declined-by-person"
    if und.get("path") == "reply":
        return "quick"
    if of_type(events, "complete"):
        return "answered"
    return "incomplete"


def totals(events: list[dict]) -> dict[str, Any]:
    usage = of_type(events, "usage")
    s1 = [u for u in usage if u.get("bucket") == "s1"]
    s2 = [u for u in usage if u.get("bucket") == "s2"]
    done = (of_type(events, "complete") or [{}])[0]
    waits = [r.get("waited_ms", 0) for r in of_type(events, "approval_result")]
    return {
        "total_ms": done.get("t"),
        "route": done.get("route"),
        "jev_calls": sum(u.get("calls", 0) for u in s1),
        "jev_cost_usd": round(sum(u.get("cost_usd") or 0 for u in s1), 6),
        "gemini_calls": sum(u.get("calls", 0) for u in s2),
        "gemini_cost_usd": round(sum(u.get("cost_usd") or 0 for u in s2), 6),
        "approval_wait_ms": sum(waits),
        "tools": [e["name"] for e in of_type(events, "tool_call")],
    }


def models(events: list[dict]) -> dict[str, list[str]]:
    jev = set()
    for kind in ("guard", "understand", "plan"):
        for e in of_type(events, kind):
            jev.add(((e.get("data") or {}).get("raw") or {}).get("model"))
    gem = {u.get("model") for u in of_type(events, "usage") if u.get("bucket") == "s2"}
    return {"jev": sorted(m for m in jev if m), "gemini": sorted(m for m in gem if m)}


# --- scrub: a recording is published, so check what is in it -----------------------------

SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)api[_-]?key[\"']?\s*[:=]\s*[\"'][A-Za-z0-9_\-]{16,}"),
]
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def scrub_report(events: list[dict], extra_secrets: list[str]) -> dict[str, Any]:
    blob = json.dumps(events)
    hits = [p.pattern for p in SECRET_PATTERNS if p.search(blob)]
    hits += [
        f"configured secret ({len(s)} chars)" for s in extra_secrets if s and s in blob
    ]
    return {"secrets": hits, "emails": sorted(set(EMAIL.findall(blob)))}


def env_secrets() -> list[str]:
    out: list[str] = []
    for name in (".env", ".env.local"):
        p = ROOT / name
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.startswith("#"):
                    _, _, v = line.partition("=")
                    v = v.strip().strip("\"'")
                    if len(v) >= 12:
                        out.append(v)
    return out


# --- recording ---------------------------------------------------------------------------


def describe(events: list[dict]) -> str:
    t = totals(events)
    return (
        f"story={story(events):<18} total={t['total_ms']}ms  jev={t['jev_calls']} calls ${t['jev_cost_usd']:.5f}  "
        f"gemini={t['gemini_calls']} calls ${t['gemini_cost_usd']:.5f}  tools={t['tools']}  route={t['route']}"
    )


def record(sc: Scenario, takes: int, client: httpx.Client, keep: bool) -> bool:
    good: list[list[dict]] = []
    for i in range(1, takes + 1):
        try:
            events = run_take(client, sc)
        except Exception as exc:
            print(f"  take {i}: FAILED to run: {exc!r}")
            continue
        s = story(events)
        ok = s in sc.story and (sc.check is None or sc.check(events))
        print(f"  take {i}: {'ok ' if ok else 'BAD'} {describe(events)}")
        if ok:
            good.append(events)
    if not good:
        print(f"  no valid take for {sc.slug}")
        return False
    best = min(good, key=lambda e: totals(e)["total_ms"] or 10**9)
    report = scrub_report(best, env_secrets())
    if report["secrets"]:
        print(
            f"  REFUSING to write {sc.slug}: secret-like content found: {report['secrets']}"
        )
        return False
    if report["emails"]:
        print(
            f"  note: emails in the recording (check they are synthetic): {report['emails']}"
        )
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()
    doc = {
        "id": sc.slug,
        "title": sc.title,
        "profile": sc.profile,
        "text": sc.text,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": sha,
        "models": models(best),
        "story": story(best),
        "totals": totals(best),
        "takes_kept_from": len(good),
        "events": best,
    }
    if keep:
        OUT.mkdir(exist_ok=True)
        (OUT / f"{sc.slug}.json").write_text(
            json.dumps(doc, indent=1) + "\n", encoding="utf-8"
        )
        print(
            f"  wrote recordings/{sc.slug}.json ({len(best)} events, kept the fastest of {len(good)} valid takes)"
        )
    return True


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "slugs", nargs="*", help=f"scenarios to record: {', '.join(SCENARIOS)}"
    )
    ap.add_argument("--takes", type=int, default=3)
    ap.add_argument("--base", default=BASE)
    ap.add_argument(
        "--explore",
        metavar="TEXT",
        help="run ONE take of this text, print the story, write nothing",
    )
    ap.add_argument("--profile", default="user_a")
    ap.add_argument(
        "--approver",
        default=None,
        help="with --explore: answer an approval as this profile",
    )
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    with httpx.Client(base_url=args.base, timeout=60) as client:
        if args.explore:
            sc = Scenario(
                "explore",
                "explore",
                args.profile,
                args.explore,
                set(),
                approver=args.approver,
            )
            events = run_take(client, sc)
            print(describe(events))
            for e in events:
                if e["type"] in (
                    "guard",
                    "understand",
                    "plan",
                    "safety",
                    "approval_input",
                    "approval_result",
                    "complete",
                    "error",
                ):
                    d = e.get("data") or e
                    shown = {
                        k: d[k]
                        for k in (
                            "verdict",
                            "path",
                            "category",
                            "outcome",
                            "rule",
                            "decision",
                            "tier",
                            "model",
                            "reply",
                            "message",
                            "by",
                            "approve",
                        )
                        if k in d
                    }
                    print(
                        f"  {e['t']:>6}ms {e['type']:<16} {json.dumps(shown, default=str)[:220]}"
                    )
            return 0
        slugs = args.slugs or list(SCENARIOS)
        bad = [s for s in slugs if s not in SCENARIOS]
        if bad:
            print(f"unknown scenario(s): {bad}. Known: {list(SCENARIOS)}")
            return 2
        failed = 0
        for slug in slugs:
            print(f"{slug}: {SCENARIOS[slug].title}")
            if not record(SCENARIOS[slug], args.takes, client, keep=not args.no_write):
                failed += 1
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
