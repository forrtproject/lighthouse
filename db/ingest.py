"""Fetch open metadata about the papers in the database into data/raw/; db/build.py then loads it.

Runs only when called: no build, deployment or page request starts it.

    python db/ingest.py list                 # every source, its licence and whether it may be used
    python db/ingest.py plan                 # how many requests a full run would send
    python db/ingest.py fetch openalex       # or: crossref, datacite, ror, pageviews, all
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from register import REGISTER, NotAllowed, require_open  # noqa: E402
from suppression import SUPPRESSION_PATH, Suppressions, author_keys, normalise_doi, orcid_id, work_keys  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
BATCH = 50
MAX_WAIT = 120
OPENALEX_FIELDS = ("id,doi,ids,type,language,open_access,primary_location,biblio,authorships,topics,counts_by_year,"
                   "cited_by_count,referenced_works")
CROSSREF_FIELDS = "DOI,type,ISSN,container-title,publisher,volume,issue,page"
DATACITE_FIELDS = ("doi", "types", "publisher", "language")


def user_agent() -> str:
    contact = os.environ.get("LIGHTHOUSE_CONTACT")
    return "scholarly-metadata-ingest/0.1" + (f" ({contact})" if contact else "")


def http_get(url: str) -> bytes:
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": user_agent()}), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            wait = int(e.headers.get("Retry-After") or 0) if (e.headers.get("Retry-After") or "0").isdigit() else 0
            if e.code not in (429, 500, 502, 503, 504) or attempt == 4 or wait > MAX_WAIT:
                raise
            time.sleep(wait or 2 ** attempt)
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def get_json(url: str, **params) -> dict:
    return json.loads(http_get(url + ("?" + urllib.parse.urlencode(params) if params else "")))


class Cache:
    """One JSON line per key. A null record means the source was asked and has nothing."""

    def __init__(self, raw: Path, name: str):
        self.path = raw / f"{name}.jsonl"

    def read(self) -> dict[str, dict | None]:
        if not self.path.exists():
            return {}
        with self.path.open(encoding="utf-8") as f:
            return {row["key"]: row["record"] for row in map(json.loads, f)}

    def replace(self, records: dict[str, dict | None]) -> None:
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            f.writelines(json.dumps({"key": k, "record": r}, ensure_ascii=False) + "\n" for k, r in records.items())
        tmp.replace(self.path)

    def append(self, records: dict[str, dict | None]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.writelines(json.dumps({"key": k, "record": r}, ensure_ascii=False) + "\n" for k, r in records.items())


def openalex_batch(dois: list[str]) -> list[dict]:
    key = os.environ.get("OPENALEX_API_KEY")
    return get_json("https://api.openalex.org/works", filter="doi:" + "|".join(dois), select=OPENALEX_FIELDS, **{"per-page": 100},
                    **({"api_key": key} if key else {}))["results"]


def crossref_batch(dois: list[str]) -> list[dict]:
    return get_json("https://api.crossref.org/works", filter=",".join(f"doi:{d}" for d in dois), rows=100, select=CROSSREF_FIELDS)["message"]["items"]


def datacite_batch(dois: list[str]) -> list[dict]:
    rows = get_json("https://api.datacite.org/dois", ids=",".join(dois), **{"page[size]": 100})["data"]
    return [{k: r["attributes"].get(k) for k in DATACITE_FIELDS} for r in rows]


def redact_authors(record: dict, suppressions: Suppressions) -> dict:
    """Erased people must not come back into the cache."""
    for a in record.get("authorships") or []:
        if suppressions.blocks("author", openalex_author_keys(a)):
            position = a.get("author_position")
            a.clear()
            a["author_position"] = position
    return record


def openalex_author_keys(authorship: dict) -> list[str]:
    author = authorship.get("author") or {}
    keys = author_keys(None, None, author.get("display_name"), orcid_id(author.get("orcid")))
    if raw := authorship.get("raw_author_name"):
        keys += author_keys(None, None, raw, None)
    return keys + ([f"openalex:{author['id'].rsplit('/', 1)[-1]}"] if author.get("id") else [])


def purge_caches(raw: Path, suppressions: Suppressions) -> None:
    for name in ("openalex", "crossref", "datacite"):
        cache = Cache(raw, name)
        if cache.path.exists():
            cache.replace({d: r and redact_authors(r, suppressions) for d, r in cache.read().items()
                           if not suppressions.blocks("work", work_keys(d, None, None, None))})


def fetch_by_doi(name: str, dois: list[str], batch, cache: Cache, suppressions: Suppressions, pause: float = 0.2) -> dict[str, int]:
    # These characters separate values in the filters, so such DOIs cannot be asked for in a batch.
    todo = [d for d in dois if not set(d) & set(",|")]
    skipped = len(dois) - len(todo)
    done = cache.read()
    todo = [d for d in todo if d not in done]
    found = 0
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        records: dict[str, dict | None] = dict.fromkeys(part)
        for r in batch(part):
            doi = normalise_doi(r.get("doi") or r.get("DOI"))
            # A source can answer with a different, canonical DOI. Guessing which request it belongs to would be a silent merge.
            if doi in records and records[doi] is None:
                records[doi] = redact_authors(r, suppressions)
                found += 1
        cache.append(records)
        print(f"\r  {name}: {min(i + BATCH, len(todo)):,} of {len(todo):,} asked", end="", flush=True)
        time.sleep(pause)
    if todo:
        print()
    return {"asked": len(todo), "found": found, "already cached": len(dois) - skipped - len(todo), "cannot be asked": skipped}


def database_dois(con, suppressions: Suppressions) -> list[str]:
    return [d for (d,) in con.execute("SELECT doi FROM work WHERE doi IS NOT NULL ORDER BY doi")
            if not suppressions.blocks("work", work_keys(d, None, None, None))]


def fetch_openalex(con, raw: Path, suppressions: Suppressions) -> dict:
    return fetch_by_doi("OpenAlex", database_dois(con, suppressions), openalex_batch, Cache(raw, "openalex"), suppressions)


def missing_from(raw: Path, dois: list[str], *names: str) -> list[str]:
    known = {k for n in names for k, r in Cache(raw, n).read().items() if r}
    return [d for d in dois if d not in known]


def fetch_crossref(con, raw: Path, suppressions: Suppressions) -> dict:
    return fetch_by_doi("Crossref", missing_from(raw, database_dois(con, suppressions), "openalex"), crossref_batch, Cache(raw, "crossref"), suppressions, 0.5)


def fetch_datacite(con, raw: Path, suppressions: Suppressions) -> dict:
    return fetch_by_doi("DataCite", missing_from(raw, database_dois(con, suppressions), "openalex", "crossref"), datacite_batch, Cache(raw, "datacite"), suppressions, 0.5)


def fetch_ror(con, raw: Path, suppressions: Suppressions) -> dict:
    wanted = {i["ror"] for r in Cache(raw, "openalex").read().values() if r for a in r.get("authorships") or []
              for i in a.get("institutions") or [] if i.get("ror")}
    if not wanted:
        raise NotAllowed("fetch openalex first: it names the institutions to look up")
    release = get_json("https://zenodo.org/api/records", q="conceptrecid:6347574", sort="mostrecent", size=1)["hits"]["hits"][0]
    if release["metadata"]["license"]["id"] != "cc-zero":
        raise NotAllowed("the newest ROR release is no longer CC0: check its terms")
    archive = next(f for f in release["files"] if f["key"].endswith(".zip"))
    with zipfile.ZipFile(io.BytesIO(http_get(archive["links"]["self"]))) as z:
        name = min((n for n in z.namelist() if n.endswith(".json")), key=len)
        organisations = json.loads(z.read(name))
    cache = Cache(raw, "ror")
    cache.path.unlink(missing_ok=True)
    records = {o["id"]: {"locations": o.get("locations")} for o in organisations if o["id"] in wanted}
    cache.append(records)
    return {"wanted": len(wanted), "found": len(records)}


def fetch_pageviews(con, raw: Path, suppressions: Suppressions) -> dict:
    cache = Cache(raw, "pageviews")
    done = cache.read()
    urls = [u for (u,) in con.execute("SELECT url FROM wikipedia_article ORDER BY url") if u not in done]
    last = date.today().year - 1
    found = 0
    for url in urls:
        parts = urllib.parse.urlsplit(url)
        title = urllib.parse.quote(urllib.parse.unquote(parts.path.removeprefix("/wiki/")), safe="")
        try:
            items = get_json(f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{parts.netloc}/all-access/user/{title}/monthly/20160101/{last}1231")["items"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            items = []
        years: dict[str, int] = {}
        for x in items:
            years[x["timestamp"][:4]] = years.get(x["timestamp"][:4], 0) + x["views"]
        cache.append({url: years or None})
        found += bool(years)
        time.sleep(0.1)
    return {"asked": len(urls), "found": found}


# In dependency order: later ones only ask for what earlier ones lack.
FETCHERS = {"openalex": ("OpenAlex", fetch_openalex), "crossref": ("Crossref", fetch_crossref), "datacite": ("DataCite", fetch_datacite),
            "ror": ("ROR", fetch_ror), "pageviews": ("Wikimedia pageviews", fetch_pageviews)}


def fetch(which: str, database: Path, raw: Path, suppressions: Suppressions, refresh: bool = False) -> dict:
    source, fetcher = FETCHERS[which]
    entry = require_open(source)
    if entry["requires_contact"] and not os.environ.get("LIGHTHOUSE_CONTACT"):
        raise NotAllowed(f"{source} asks automated clients to say who runs them: set LIGHTHOUSE_CONTACT to a project page or address you are happy to share")
    if refresh:
        Cache(raw, which).path.unlink(missing_ok=True)
    con = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return fetcher(con, raw, suppressions)
    finally:
        con.close()


def plan(database: Path, raw: Path, suppressions: Suppressions) -> dict[str, int]:
    """Upper bounds: Crossref and DataCite are asked only for what the sources before them lack."""
    con = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    try:
        dois = database_dois(con, suppressions)
        articles = {u for (u,) in con.execute("SELECT url FROM wikipedia_article")}
    finally:
        con.close()
    by_doi = {n: -(-len([d for d in dois if d not in Cache(raw, n).read()]) // BATCH) for n in ("openalex", "crossref", "datacite")}
    return {**by_doi, "ror": 2, "pageviews": len(articles - Cache(raw, "pageviews").read().keys())}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    p = sub.add_parser("plan")
    f = sub.add_parser("fetch")
    f.add_argument("source", choices=[*FETCHERS, "all"])
    f.add_argument("--refresh", action="store_true", help="discard the cached answers and ask again")
    for x in (p, f):
        x.add_argument("--database", type=Path, default=ROOT / "data" / "lighthouse.db")
    args = ap.parse_args()
    if args.command == "list":
        for status in ("open", "unclear", "permission", "not_needed"):
            print(f"\n{status.replace('_', ' ').upper()}")
            for name, e in REGISTER.items():
                if e["status"] == status:
                    print(f"  {name}: {e['licence'] or 'no licence found'}" + (f"\n      {e['note']}" if e["note"] else ""))
        return
    if not args.database.exists():
        ap.error(f"{args.database} does not exist; run db/build.py first")
    if args.command == "plan":
        for which, n in plan(args.database, RAW, Suppressions(SUPPRESSION_PATH)).items():
            print(f"  {which:<10} at most {n:,} requests" + (", one of them a 40 MB download" if which == "ror" else ""))
        return
    failed = False
    for which in FETCHERS if args.source == "all" else [args.source]:
        try:
            result = fetch(which, args.database, RAW, Suppressions(SUPPRESSION_PATH), args.refresh)
            print(f"{which}: " + ", ".join(f"{k} {v:,}" for k, v in result.items()))
        except (NotAllowed, urllib.error.URLError) as e:
            failed = True
            print(f"{which}: skipped, {e}", file=sys.stderr)
    print("Run db/build.py to load what was fetched.")
    sys.exit(failed)


if __name__ == "__main__":
    main()
