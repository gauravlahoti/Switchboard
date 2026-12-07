"""Write recordings/profiles.json: the profile menu a public tour serves.

The hosted tour must not build the whole agent just to list three people, so the menu is
exported once from app/policy.toml. Re-run after editing the profiles or approvers:

    uv run python scripts/export_profiles.py

tests/unit/test_public_mode.py fails if the committed file drifts from policy.toml.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import identity  # noqa: E402

OUT = ROOT / "recordings" / "profiles.json"


def build() -> dict:
    return {"profiles": identity.catalog(), "default": "user_a"}


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
