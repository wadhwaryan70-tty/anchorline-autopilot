"""Item store (data/items.jsonl) and dedupe into events."""
from __future__ import annotations
import re
from .. import log


def known_ids() -> set:
    return {r["id"] for r in log.read_jsonl("items")}


def add(items: list[dict]) -> list[dict]:
    """Store new items (dedupe by URL hash). Returns only the new ones. Raw text is kept short."""
    seen = known_ids()
    new = []
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        log.append("items", it)
        new.append(it)
    return new


def _key(title: str) -> str:
    w = re.findall(r"[a-z]{4,}", title.lower())
    return " ".join(sorted(set(w))[:8])


def events_for(items: list[dict]) -> dict[str, list[dict]]:
    """Group same-symbol items with near-identical titles into one event id."""
    groups: dict[str, list[dict]] = {}
    for it in items:
        sym = it["symbols"][0] if it.get("symbols") else "?"
        groups.setdefault(f"{sym}:{_key(it['title'])}", []).append(it)
    return groups
