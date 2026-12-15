"""The list of erased entries. It outlives the generated database and is applied on every import."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

SUPPRESSION_PATH = Path(__file__).resolve().parent / "suppressions.json"
KINDS = ("work", "author", "record", "effect", "references")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def normalise_doi(value: object) -> str | None:
    s = str(value or "").strip()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s, flags=re.I).strip().lower()
    return s if DOI_RE.match(s) else None


def work_keys(doi: object, title: object, year: object, url: object) -> list[str]:
    """A DOI identifies a work alone: a preprint and its article can share title and year."""
    if d := normalise_doi(doi):
        return [f"doi:{d}"]
    keys = []
    if title:
        core = re.sub(r"\W+", "", str(title).casefold())
        keys.append(f"title:{core}|{str(year or '').removesuffix('.0')}")
    if url:
        keys.append(f"url:{str(url).strip()}")
    return keys


def name_key(name: str) -> str:
    return "name:" + " ".join(name.casefold().split())


def orcid_id(value: object) -> str | None:
    m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", str(value or "").upper())
    return m.group(0) if m else None


def author_keys(given: str | None, family: str | None, literal: str | None, orcid: str | None) -> list[str]:
    name = literal or " ".join(x for x in (given, family) if x)
    return ([name_key(name)] if name else []) + ([f"orcid:{orcid}"] if orcid else [])


def record_key(source: str, key: str) -> str:
    return f"{source.casefold()}:{key}"


def digest(kind: str, key: str) -> str:
    return hashlib.sha256(f"{kind}|{key}".encode()).hexdigest()


class Suppressions:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.entries: list[dict] = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else []
        self._hashes: dict[str, set[str]] = defaultdict(set)
        for e in self.entries:
            if e["kind"] not in KINDS:
                raise ValueError(f"unknown suppression kind {e['kind']!r} in {path}")
            self._hashes[e["kind"]].add(e["sha256"])

    def blocks(self, kind: str, keys: list[str]) -> bool:
        return any(digest(kind, k) in self._hashes[kind] for k in keys)

    def add(self, kind: str, keys: list[str], reason: str | None = None, reference: str | None = None) -> None:
        for k in keys:
            h = digest(kind, k)
            if h not in self._hashes[kind]:
                self._hashes[kind].add(h)
                self.entries.append({"kind": kind, "sha256": h, "erased_on": date.today().isoformat(),
                                     "reason": reason, "reference": reference})

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)
