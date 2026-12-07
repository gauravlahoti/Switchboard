"""Hosted tour mode: a read-only gate, plus a hidden owner unlock.

A hosted Switchboard is a tour. It replays recorded runs, holds no model key that a
visitor can reach, and changes nothing. One middleware applies that rule to every route,
present and future: any method other than GET or HEAD is refused.

The owner unlock is the one way in. A request carrying the owner passphrase in the
`x-switchboard-owner` header may run the agent, answer its approvals and reset the demo
data, and nothing more. Repeated wrong passphrases lock the unlock for a while. With no
passphrase configured there is no unlock at all.

This file sits beside server.py, not inside `app/`, on purpose: `app/__init__.py` builds
the whole agent, and a public visitor must never pay for (or reach) that.

Pattern taken from the Agentic Harness (its public tour mode and owner unlock).
"""

from __future__ import annotations

import hmac
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

OWNER_HEADER = "x-switchboard-owner"
READ_METHODS = frozenset({"GET", "HEAD"})
# The only writes an owner may make. Approvals carry the run id in the path.
OWNER_ROUTES = frozenset({"/api/run", "/api/demo/reset"})
OWNER_PREFIXES = ("/api/approve/",)
PUBLIC_REFUSAL = (
    "This is a read-only tour. To run Switchboard, run it on your own machine."
)
MAX_OWNER_MISSES = 10
OWNER_WINDOW_SECONDS = 600.0
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@dataclass
class Gate:
    """The mode this process runs in, and the owner check."""

    public: bool = False
    owner_key: str | None = None
    allowed_hosts: tuple[str, ...] = ()
    clock: Callable[[], float] = time.monotonic
    _misses: list[float] = field(default_factory=list, repr=False)

    def check_owner(self, given: str) -> bool:
        """True only for the right passphrase. Constant-time, and locked after many misses.

        Outside public mode everyone is the owner: a local console has no gate.
        """
        if not self.public:
            return True
        if not self.owner_key or not given:
            return False
        now = self.clock()
        self._misses[:] = [t for t in self._misses if now - t < OWNER_WINDOW_SECONDS]
        if len(self._misses) >= MAX_OWNER_MISSES:
            return False
        if hmac.compare_digest(given.encode(), self.owner_key.encode()):
            return True
        self._misses.append(now)
        return False

    def owner_may(self, method: str, path: str) -> bool:
        """The writes an owner is allowed, and only those."""
        if method != "POST":
            return False
        return path in OWNER_ROUTES or path.startswith(OWNER_PREFIXES)

    def health(self, owner: bool, given_header: bool) -> dict[str, object]:
        """What /api/health says. It never says anything about a key's value."""
        mode = (
            "owner" if self.public and owner else "public" if self.public else "local"
        )
        can_run = (not self.public) or owner
        has_key = bool(os.environ.get("TYPESAFE_API_KEY"))
        return {
            "mode": mode,
            "key": "present" if can_run and has_key else "missing",
            # Lets the page say "wrong passphrase" without ever echoing it.
            "owner_denied": bool(self.public and given_header and not owner),
        }


def from_env(environ: Mapping[str, str] | None = None) -> Gate:
    """Read the mode from the environment. A bad SWITCHBOARD_PUBLIC value stops startup."""
    env = os.environ if environ is None else environ
    flag = env.get("SWITCHBOARD_PUBLIC", "0").strip() or "0"
    if flag not in ("0", "1"):
        raise ValueError("SWITCHBOARD_PUBLIC must be 0 or 1")
    key = env.get("SWITCHBOARD_OWNER_KEY", "").strip() or None
    hosts = tuple(
        h.strip()
        for h in env.get("SWITCHBOARD_ALLOWED_HOSTS", "").split(",")
        if h.strip()
    )
    return Gate(public=flag == "1", owner_key=key, allowed_hosts=hosts)


def _versioned_clip(request: Request) -> bool:
    return (
        request.url.path.startswith("/static/tour/audio/")
        and "v" in request.query_params
    )


def install(server: FastAPI, gate: Gate) -> None:
    """Attach the gate to a FastAPI app. In local mode this adds headers and nothing else."""
    if gate.public:
        # Extra host names count only in public mode: a local console stays on localhost.
        hosts = ["127.0.0.1", "localhost", *gate.allowed_hosts]
        server.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

        @server.middleware("http")
        async def read_only(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            given = request.headers.get(OWNER_HEADER, "")
            # Checked once per request, so one wrong passphrase counts as one miss.
            request.state.owner = gate.check_owner(given)
            request.state.owner_header = bool(given)
            if request.method not in READ_METHODS and not (
                request.state.owner and gate.owner_may(request.method, request.url.path)
            ):
                return JSONResponse({"detail": PUBLIC_REFUSAL}, status_code=403)
            return await call_next(request)

    @server.middleware("http")
    async def add_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        # Re-check page files on every load (a cheap 304 when unchanged), so an update shows.
        response.headers["Cache-Control"] = "no-cache"
        if gate.public and _versioned_clip(request) and response.status_code == 200:
            # A new take gets a new ?v=, so a hosted page may keep a clip for good.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
