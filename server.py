"""FastAPI server: serves the Switchboard console and, when hosted, its tour.

Two modes, chosen by SWITCHBOARD_PUBLIC (see public_mode.py):
- local (default): the full console. The live agent loads at startup.
- public: a read-only tour. Every write returns 403 unless the request carries the owner
  passphrase, and the live agent loads only when the owner first uses it.

The live agent (ADK workflow, Jev, Gemini) lives in app/live.py.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

load_dotenv()

import public_mode  # noqa: E402
from run_models import ApprovalDecision, RunRequest, RunResponse  # noqa: E402

gate = public_mode.from_env()
server = FastAPI(title="Switchboard")
_background: set[asyncio.Task[None]] = set()
public_mode.install(server, gate)

UI_PATH = Path(__file__).parent / "static" / "index.html"
# The profile menu, written once from policy.toml (scripts/export_profiles.py). A public
# tour reads this instead of building the agent just to list three people.
PROFILES_PATH = Path(__file__).parent / "recordings" / "profiles.json"


def _live() -> Any:
    """The live agent, loaded on first use. A public visitor never triggers this."""
    from app import live

    return live


@server.get("/")
async def index() -> Response:
    if gate.public:
        # A hosted copy marks the page before the first paint, so a visitor never sees the
        # composer flash up before it is hidden. An owner who has unlocked removes the mark.
        page = UI_PATH.read_text(encoding="utf-8").replace(
            "<body>", '<body class="tour-only">', 1
        )
        return HTMLResponse(page)
    return FileResponse(UI_PATH, media_type="text/html")


@server.get("/favicon.ico", include_in_schema=False)
async def favicon() -> FileResponse:
    return FileResponse(
        UI_PATH.parent / "brand" / "favicon.svg", media_type="image/svg+xml"
    )


server.mount("/static", StaticFiles(directory=UI_PATH.parent), name="static")


@server.on_event("startup")
async def warm_up() -> None:
    """Locally, pay the first Vertex call's one-off cost now, not on a person.

    Hosted, nothing is warmed: a tour must not spend a model call just by being opened.
    """
    if not gate.public:
        task = asyncio.create_task(_live().warm_up())
        _background.add(task)  # keep a reference, or the loop may drop a running task
        task.add_done_callback(_background.discard)


@server.get("/api/health")
async def health(request: Request) -> dict[str, object]:
    owner = bool(getattr(request.state, "owner", not gate.public))
    given = bool(getattr(request.state, "owner_header", False))
    return gate.health(owner, given)


@server.get("/api/profiles")
async def profiles() -> Any:
    if gate.public:
        if not PROFILES_PATH.is_file():
            return JSONResponse({"detail": "profiles not exported"}, status_code=503)
        return json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    return await _live().profiles()


RECORDINGS_DIR = Path(__file__).parent / "recordings"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


@server.get("/api/recording/{slug}")
async def recording(slug: str) -> FileResponse:
    """A recorded run for the tour. The slug is checked, so this can only read recordings/*.json."""
    path = RECORDINGS_DIR / f"{slug}.json"
    if not _SLUG.match(slug) or slug == "profiles" or not path.is_file():
        raise HTTPException(status_code=404, detail="no such recording")
    return FileResponse(path, media_type="application/json")


@server.post("/api/demo/reset")
async def reset_demo() -> dict[str, str]:
    return await _live().reset_demo()


@server.post("/api/run", response_model=RunResponse)
async def start_run(req: RunRequest) -> RunResponse:
    return await _live().start_run(req)


@server.post("/api/approve/{run_id}")
async def approve(run_id: str, body: ApprovalDecision) -> dict[str, str]:
    return await _live().approve(run_id, body)


@server.get("/api/stream/{run_id}")
async def stream_run(run_id: str) -> EventSourceResponse:
    # A stream exists only after a run has started, and starting one loads the agent. If it
    # is not loaded, no run can exist, so answer 404 without loading it for a stranger.
    if "app.live" not in sys.modules:
        raise HTTPException(status_code=404, detail="run not found")
    return await _live().stream_run(run_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(server, host="127.0.0.1", port=5174, log_level="info")
