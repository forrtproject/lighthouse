"""Erase entries from the Lighthouse database and stop later builds from importing them again.

    python db/erase.py work 10.1234/abcd
    python db/erase.py author --name "Jane Doe" --name "J. Doe" --orcid 0000-0000-0000-0000
    python db/erase.py record FReD fe01188
    python db/erase.py effect elderly_priming

Nothing changes until --apply is given.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import purge_caches  # noqa: E402
from load_enrichment import ERASED  # noqa: E402
from load_flora import NAME_COLUMNS  # noqa: E402
from suppression import SUPPRESSION_PATH, Suppressions, author_keys, name_key, normalise_doi, orcid_id, record_key, work_keys  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WORK_COLUMNS = "doi, title, publication_year, url"
UNUSED_WORK = " AND ".join(f"work_id NOT IN (SELECT {c} FROM {t})" for t, c in (
    ("effect_work", "work_id"), ("replication_link", "original_work_id"), ("replication_link", "replicating_work_id"),
    ("claim", "work_id"), ("estimate", "reported_in_work_id"), ("authorship", "work_id"),
    ("citation", "citing_work_id"), ("citation", "cited_work_id")))


class NotFound(Exception):
    pass


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA secure_delete = ON")
    return con


def ids(con, sql: str, params: tuple = ()) -> set[int]:
    return {r[0] for r in con.execute(sql, params) if r[0] is not None}


def delete_ids(con, table: str, column: str, values: set[int], condition: str = "1") -> None:
    con.executemany(f"DELETE FROM {table} WHERE {column} = ? AND {condition}", [(v,) for v in values])


def row_counts(con) -> dict[str, int]:
    tables = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tables}


def named_authors(con) -> int:
    return con.execute("SELECT count(*) FROM byline_author WHERE coalesce(given_name, family_name, literal_name, orcid) IS NOT NULL").fetchone()[0]


def delete_records(con, records: set[int], works: set[int] = frozenset(), effects: set[int] = frozenset()) -> None:
    """Delete the records and entities, then whatever only they supported. Other rows are left alone."""
    links, claims, estimates, neighbours = set(), set(), set(), set(works)
    for r in records:
        links |= ids(con, "SELECT replication_link_id FROM replication_link_source WHERE source_record_id = ?", (r,))
        claims |= ids(con, "SELECT claim_id FROM claim_replication WHERE source_record_id = ?", (r,))
        estimates |= ids(con, "SELECT estimate_id FROM claim_replication_estimate WHERE source_record_id = ?", (r,))
        neighbours |= ids(con, "SELECT work_id FROM effect_work_source WHERE source_record_id = ?", (r,))
    for link in links:
        neighbours |= {w for row in con.execute("SELECT original_work_id, replicating_work_id FROM replication_link "
                                                "WHERE replication_link_id = ?", (link,)) for w in row}
    edges = {row for r in records for row in con.execute("SELECT effect_id, work_id, role FROM effect_work_source WHERE source_record_id = ?", (r,))}

    delete_ids(con, "source_record", "source_record_id", records)
    delete_ids(con, "effect", "effect_id", set(effects))
    delete_ids(con, "work", "work_id", set(works))
    con.executemany("DELETE FROM effect_work WHERE effect_id = ? AND work_id = ? AND role = ? AND NOT EXISTS (SELECT 1 FROM effect_work_source s "
                    "WHERE s.effect_id = effect_work.effect_id AND s.work_id = effect_work.work_id AND s.role = effect_work.role)", list(edges))
    delete_ids(con, "estimate", "estimate_id", estimates, "estimate_id NOT IN (SELECT estimate_id FROM claim_replication_estimate)")
    delete_ids(con, "claim", "claim_id", claims, "claim_id NOT IN (SELECT claim_id FROM claim_replication)")
    delete_ids(con, "replication_link", "replication_link_id", links, "replication_link_id NOT IN (SELECT replication_link_id FROM replication_link_source)")
    delete_ids(con, "work", "work_id", neighbours, UNUSED_WORK)
    for table, user in (("venue", "work"), ("keyword", "claim_keyword"), ("wikipedia_article", "effect_wikipedia"),
                        ("notice_publication", "integrity_notice"), ("raw_affiliation", "authorship_affiliation")):
        key = f"{table}_id"
        con.execute(f"DELETE FROM {table} WHERE {key} NOT IN (SELECT {key} FROM {user} WHERE {key} IS NOT NULL)")


def keys_of_work(con, work_id: int) -> set[str]:
    """Every key a rebuild could meet this work under: without a DOI, each source matches on its own title."""
    doi, title, year, url = con.execute(f"SELECT {WORK_COLUMNS} FROM work WHERE work_id = ?", (work_id,)).fetchone()
    keys = set(work_keys(doi, title, year, url))
    if doi:
        return keys
    for record, suffix in con.execute(
            "SELECT source_record_id, '' FROM effect_work_source WHERE work_id = :w UNION ALL "
            "SELECT source_record_id, iif(l.original_work_id = :w, '_o', '_r') FROM replication_link_source JOIN replication_link l "
            "USING (replication_link_id) WHERE :w IN (l.original_work_id, l.replicating_work_id)", {"w": work_id}).fetchall():
        v = dict(con.execute("SELECT field, value FROM source_value WHERE source_record_id = ?", (record,)))
        keys |= set(work_keys(None, v.get("title" + suffix, title), v.get("year" + suffix, year), v.get("url" + suffix, url)))
    return keys


def records_of_work(con, work_id: int | None, keys: set[str]) -> set[int]:
    found = set()
    if work_id:
        found |= ids(con, "SELECT s.source_record_id FROM replication_link_source s JOIN replication_link l USING (replication_link_id) "
                          "WHERE ? IN (l.original_work_id, l.replicating_work_id)", (work_id,))
        found |= ids(con, "SELECT source_record_id FROM effect_work_source WHERE work_id = ?", (work_id,))
    # Rows the loader rejected have no work: their papers exist only as source values.
    cells: dict[int, dict[str, str]] = {}
    for record, field, value in con.execute("SELECT source_record_id, field, value FROM source_value WHERE field GLOB 'doi*' OR field GLOB 'title*' "
                                            "OR field GLOB 'year*' OR field GLOB 'url*'"):
        cells.setdefault(record, {})[field] = value
    for record, v in cells.items():
        for suffix in ("", "_o", "_r"):
            if keys & set(work_keys(*(v.get(c + suffix) for c in ("doi", "title", "year", "url")))):
                found.add(record)
    return found


def erase_work(con, suppressions: Suppressions, identifier: str, **why) -> list[str]:
    doi = normalise_doi(identifier)
    row = con.execute(f"SELECT work_id, {WORK_COLUMNS} FROM work WHERE " + ("doi = ?" if doi else "work_id = ? OR url = ?"),
                      (doi,) if doi else (int(identifier) if identifier.isdigit() else -1, identifier)).fetchone()
    keys = keys_of_work(con, row[0]) if row else set()
    if doi:
        keys.add(f"doi:{doi}")
    records = records_of_work(con, row and row[0], keys)
    if not row and not records:
        raise NotFound(f"no work {identifier!r}; give a DOI, a URL or a work_id")
    titles = [row[2]] if row else []
    delete_records(con, records, works={row[0]} if row else set())
    suppressions.add("work", sorted(keys), **why)
    return [doi] if doi else titles


def erase_record(con, suppressions: Suppressions, source: str, key: str, **why) -> list[str]:
    found = ids(con, "SELECT source_record_id FROM source_record JOIN source_dataset USING (source_dataset_id) JOIN source s USING (source_id) "
                     "WHERE lower(s.name) = lower(?) AND record_key = ?", (source, key))
    if not found:
        raise NotFound(f"no record {key!r} from source {source!r}")
    if source.casefold() not in ("flora", "fred"):
        raise NotFound("sheet rows have no stable id: erase the work or the effect instead")
    delete_records(con, found)
    suppressions.add("record", [record_key(source, key)], **why)
    return [key]


def erase_effect(con, suppressions: Suppressions, slug: str, **why) -> list[str]:
    found = ids(con, "SELECT effect_id FROM effect WHERE slug = ?", (slug,))
    if not found:
        raise NotFound(f"no effect {slug!r}")
    records = ids(con, "SELECT source_record_id FROM effect_work_source WHERE effect_id = ?", tuple(found))
    records |= ids(con, "SELECT source_record_id FROM source_value WHERE field = 'effect_id' AND value = ? "
                        "AND source_record_id IN (SELECT source_record_id FROM source_record WHERE record_key GLOB 'effects_wikipedia *')", (slug,))
    delete_records(con, records, effects=found)
    suppressions.add("effect", [slug], **why)
    return [slug]


def erase_author(con, suppressions: Suppressions, names: list[str], orcids: list[str], **why) -> list[str]:
    wanted = {name_key(n) for n in names}
    for o in orcids:
        if not orcid_id(o):
            raise NotFound(f"{o!r} is not an ORCID")
        wanted.add(f"orcid:{orcid_id(o)}")
    lines = [r for r in con.execute("SELECT work_id, source_dataset_id, position, given_name, family_name, literal_name, orcid FROM byline_author")
             if wanted & set(author_keys(*r[3:]))]
    people = {a for a, name, orcid in con.execute("SELECT author_id, display_name, orcid FROM author") if wanted & set(author_keys(None, None, name, orcid))}
    people |= {a for a, name in con.execute("SELECT author_id, name FROM author_name_variant") if name_key(name) in wanted}
    if not lines and not people:
        raise NotFound("no author matches; names must be given as printed, e.g. 'Jane A. Doe'")
    works = {r[0] for r in lines}
    affiliations = set()
    for a in people:
        if openalex_id := con.execute("SELECT openalex_id FROM author WHERE author_id = ?", (a,)).fetchone()[0]:
            wanted.add(f"openalex:{openalex_id}")
        works |= ids(con, "SELECT work_id FROM authorship WHERE author_id = ?", (a,))
        affiliations |= ids(con, "SELECT raw_affiliation_id FROM authorship_affiliation WHERE author_id = ?", (a,))
    records = set()
    for w in works:
        keys = keys_of_work(con, w)
        suppressions.add("references", sorted(keys), **why)
        records |= records_of_work(con, w, keys)
    con.executemany("UPDATE byline_author SET given_name = NULL, family_name = NULL, literal_name = NULL, orcid = NULL "
                    "WHERE work_id = ? AND source_dataset_id = ? AND position = ?", [r[:3] for r in lines])
    delete_ids(con, "work_reference", "work_id", works)
    con.executemany("DELETE FROM source_value WHERE source_record_id = ? AND field = ?", [(r, f) for r in records for f in NAME_COLUMNS])
    for a in people:
        names = [*names, *(n for (n,) in con.execute("SELECT display_name FROM author WHERE author_id = ? UNION SELECT name FROM author_name_variant WHERE author_id = ?", (a, a)))]
        con.execute("DELETE FROM authorship_affiliation WHERE author_id = ?", (a,))
        con.execute("DELETE FROM credit_role WHERE author_id = ?", (a,))
        # One nameless author per paper: the order of the others stays right, and the papers are not linked to each other.
        for (work,) in con.execute("SELECT work_id FROM authorship WHERE author_id = ?", (a,)).fetchall():
            placeholder = con.execute("INSERT INTO author (display_name) VALUES (?)", (ERASED,)).lastrowid
            con.execute("UPDATE authorship SET author_id = ? WHERE work_id = ? AND author_id = ?", (placeholder, work, a))
    delete_ids(con, "author", "author_id", people)
    delete_ids(con, "raw_affiliation", "raw_affiliation_id", affiliations,
               "raw_affiliation_id NOT IN (SELECT raw_affiliation_id FROM authorship_affiliation)")
    suppressions.add("author", sorted(wanted), **why)
    return sorted({*names, *orcids, *(" ".join(x for x in r[3:5] if x) or r[5] for r in lines), *(r[4] for r in lines if r[4])})


def similar_names(con, terms: list[str]) -> list[tuple[str, int]]:
    """Remaining names with an erased author's last name and initial: possibly the same person."""
    wanted = {(t.split()[-1].casefold(), t[0].casefold()) for t in terms if len(t.split()) > 1}
    rows = con.execute("SELECT trim(coalesce(given_name, '') || ' ' || family_name), family_name, count(*) FROM byline_author "
                       "WHERE family_name IS NOT NULL GROUP BY 1, 2 UNION ALL "
                       "SELECT display_name, display_name, count(*) FROM author GROUP BY 1 ORDER BY 1").fetchall()
    return [(name, n) for name, family, n in rows if (family.split()[-1:] or [""])[0].casefold() in {f for f, i in wanted if name[:1].casefold() == i}]


def mentions(con, terms: list[str]) -> list[tuple[str, str, int]]:
    """Free text that still contains a term as a whole word, as (table, column, rows)."""
    if not terms:
        return []
    pattern = re.compile("|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in terms), re.I)
    con.create_function("mentions_term", 1, lambda x: x is not None and bool(pattern.search(str(x))), deterministic=True)
    out = []
    for table in row_counts(con):
        for _, column, kind, *_ in con.execute(f"PRAGMA table_info({table})").fetchall():
            if kind == "TEXT" and (n := con.execute(f"SELECT count(*) FROM {table} WHERE mentions_term({column})").fetchone()[0]):
                out.append((table, column, n))
    return out


def files_mentioning(terms: list[str], database: Path) -> list[Path]:
    """Generated and source files that still hold a term; this command does not edit them."""
    needles = [t.casefold().encode() for t in terms]
    places = [p for p in (ROOT / "data").rglob("*") if p.is_file()]
    places += [p for d in (ROOT, ROOT.parent / "FReD-data" / "output", ROOT.parent / "flora-explorer" / "data") if d.is_dir()
               for p in d.glob("*") if p.suffix in (".xlsx", ".csv")]
    out = []
    for p in sorted(set(places)):
        if p.resolve() == database.resolve():
            continue
        if p.suffix == ".xlsx":
            with zipfile.ZipFile(p) as z:
                chunks = [z.read(n) for n in z.namelist() if n.endswith(".xml")]
        else:
            chunks = [p.read_bytes()]
        if any(n in c.decode("utf-8", "ignore").casefold().encode() for c in chunks for n in needles):
            out.append(p)
    return out


def erase(database: Path, suppressions: Suppressions, kind: str, apply: bool, raw: Path | None = None, **args) -> dict:
    con = connect(database)
    con.isolation_level = None
    try:
        before, names = row_counts(con), named_authors(con)
        con.execute("BEGIN IMMEDIATE")
        try:
            terms = {"work": erase_work, "author": erase_author, "record": erase_record, "effect": erase_effect}[kind](con, suppressions, **args)
            after = row_counts(con)
            names -= named_authors(con)
            left = mentions(con, terms)
            similar = similar_names(con, terms) if kind == "author" else []
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("erasing would break a reference; nothing was changed")
            if apply:
                # Saved first: if the commit fails, the entry is still blocked at the next build.
                suppressions.save()
                con.execute("COMMIT")
            else:
                con.execute("ROLLBACK")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        if apply:
            con.execute("VACUUM")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            if raw:
                purge_caches(raw, suppressions)
    finally:
        con.close()
    return {"deleted": {t: before[t] - after[t] for t in before if before[t] != after[t]}, "names": names, "similar": similar, "mentions": left, "terms": terms}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--apply", action="store_true", help="make the change; without it, only show what would go")
    common.add_argument("--reason", help="why, e.g. 'GDPR request'. Stored in clear: no personal data")
    common.add_argument("--reference", help="ticket or case number")
    common.add_argument("--database", type=Path, default=ROOT / "data" / "lighthouse.db")
    common.add_argument("--suppressions", type=Path, default=SUPPRESSION_PATH)
    sub = ap.add_subparsers(dest="kind", required=True)
    sub.add_parser("work", parents=[common]).add_argument("identifier", help="DOI, URL or work_id")
    author = sub.add_parser("author", parents=[common])
    author.add_argument("--name", action="append", default=[], dest="names", help="as printed; repeat for variants")
    author.add_argument("--orcid", action="append", default=[], dest="orcids")
    record = sub.add_parser("record", parents=[common])
    record.add_argument("source", help="FLoRA or FReD")
    record.add_argument("key", help="e.g. fe01188 or FLORA-000001")
    sub.add_parser("effect", parents=[common]).add_argument("slug")
    args = vars(ap.parse_args())
    database, path, apply, kind = args.pop("database"), args.pop("suppressions"), args.pop("apply"), args.pop("kind")
    if not database.exists():
        ap.error(f"{database} does not exist; run db/build.py first")
    try:
        result = erase(database, Suppressions(path), kind, apply, ROOT / "data" / "raw", **args)
    except NotFound as e:
        sys.exit(f"Nothing erased: {e}")
    print("Erased:" if apply else "Would erase (nothing changed yet; add --apply):")
    for t, n in result["deleted"].items():
        print(f"  {t:<28} {n:>6,}")
    if args.get("names") or args.get("orcids"):
        print(f"  {'names blanked in bylines':<28} {result['names']:>6,}")
    if result["similar"]:
        print("Similar names left in place; add --name for any that are the same person:")
        for name, n in result["similar"]:
            print(f"  {name} ({n} rows)")
    if result["mentions"]:
        print("Text that still mentions it, to review by hand:")
        for table, column, n in result["mentions"]:
            print(f"  {table}.{column}: {n} rows")
    if files := files_mentioning(result["terms"], database):
        print("Files that still contain it and that this command does not edit:")
        for p in files:
            print(f"  {p}")
    if apply:
        print(f"Added to {path}. Commit that file, or a deployment will import the entry again. Restart the site to drop it from memory.")


if __name__ == "__main__":
    main()
