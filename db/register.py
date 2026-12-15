"""Which sources may be used, and on what terms. Edit source_register.json when terms change or permission arrives."""
from __future__ import annotations

import json
from pathlib import Path

REGISTER: dict[str, dict] = json.loads((Path(__file__).resolve().parent / "source_register.json").read_text(encoding="utf-8"))


class NotAllowed(Exception):
    pass


def require_open(name: str) -> dict:
    entry = REGISTER.get(name)
    if entry is None:
        raise NotAllowed(f"{name} is not in source_register.json: check its licence and add it first")
    if entry["status"] != "open":
        raise NotAllowed(f"{name} may not be ingested ({entry['status']}): {entry['note']}")
    return entry
