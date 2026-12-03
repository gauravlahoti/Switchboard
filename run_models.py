"""Request and response shapes for the run API.

Kept in a small top-level module, away from `app/`, so server.py can declare its routes
without loading the agent (see public_mode.py for why `app/` is heavy).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RunRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    profile: str = "user_a"


class RunResponse(BaseModel):
    run_id: str


class ApprovalDecision(BaseModel):
    id: str
    approve: bool
    by: str  # profile id of the person answering. A deployed version takes this from the SSO session.
