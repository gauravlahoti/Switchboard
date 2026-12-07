"""The page head preloads the recordings the tour replays, so the welcome card does not wait for
tour.js to ask for them. A preload list that drifts from tour.json wastes a download or brings the
wait back, so the two must name the same runs."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_page_preloads_exactly_the_recordings_the_tour_replays():
    tour = json.loads(
        (ROOT / "static" / "tour" / "tour.json").read_text(encoding="utf-8")
    )
    runs = {beat["run"] for beat in tour["beats"] if beat.get("run")}
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    preloaded = set(
        re.findall(
            r'<link rel="preload" href="/api/recording/([\w-]+)" as="fetch" crossorigin>',
            html,
        )
    )
    assert preloaded == runs


def test_the_tour_data_is_preloaded_too():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert (
        '<link rel="preload" href="/static/tour/tour.json" as="fetch" crossorigin>'
        in html
    )
    assert (
        '<link rel="preload" href="/static/tour/audio/manifest.json" as="fetch" crossorigin>'
        in html
    )
