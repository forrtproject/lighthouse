"""Load what db/ingest.py fetched. It only fills gaps: titles, years and curated values are never overwritten."""
from __future__ import annotations

import csv
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from ingest import Cache, openalex_author_keys
from load_flora import add_source, file_version
from suppression import Suppressions, normalise_doi, orcid_id

INSTITUTION_TYPES = {"education", "facility", "government", "healthcare", "company", "nonprofit", "archive", "other"}
NOTICE_KINDS = {"retraction": "retraction", "correction": "correction", "expression of concern": "expression_of_concern", "reinstatement": "reinstatement"}
DATE_FORMATS = ("%m/%d/%Y %H:%M", "%m/%d/%Y", "%Y-%m-%d", "%d %B %Y")
ERASED = "(erased)"


def short_id(url: str | None) -> str | None:
    return url.rsplit("/", 1)[-1] if url else None


def iso_date(value: str | None) -> str | None:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime((value or "").strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def add_notice(con, work_id: int, kind: str, when: str | None, doi: str | None, pmid: str | None, dataset_id: int) -> None:
    notice = None
    if doi or pmid:
        con.execute("INSERT OR IGNORE INTO notice_publication (doi, pmid) VALUES (?,?)", (doi, pmid))
        notice = con.execute("SELECT notice_publication_id FROM notice_publication WHERE doi = ? OR pmid = ? ORDER BY doi IS NULL", (doi, pmid)).fetchone()[0]
    if not con.execute("SELECT 1 FROM integrity_notice WHERE work_id = ? AND kind = ? AND notice_date IS ?", (work_id, kind, when)).fetchone():
        con.execute("INSERT INTO integrity_notice (work_id, kind, notice_date, notice_publication_id, source_dataset_id) VALUES (?,?,?,?,?)",
                    (work_id, kind, when, notice, dataset_id))


def load_notices(con, csv_path: Path, dataset_id: int) -> int:
    works = {d: w for w, d in con.execute("SELECT work_id, doi FROM work WHERE doi IS NOT NULL")}
    n = 0
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            work, kind = works.get(normalise_doi(r["OriginalPaperDOI"])), NOTICE_KINDS.get((r["RetractionNature"] or "").strip().lower())
            if work and kind:
                pmid = (r["RetractionPubMedID"] or "").strip()
                add_notice(con, work, kind, iso_date(r["RetractionDate"]), normalise_doi(r["RetractionDOI"]), pmid if pmid.strip("0") else None, dataset_id)
                n += 1
    return n


class Enricher:
    def __init__(self, con: sqlite3.Connection, raw: Path, suppressions: Suppressions, report: dict):
        self.con, self.raw, self.suppressions, self.report = con, raw, suppressions, report
        self.works = {d: w for w, d in con.execute("SELECT work_id, doi FROM work WHERE doi IS NOT NULL")}

    def cached(self, name: str) -> dict[str, dict]:
        return {k: r for k, r in Cache(self.raw, name).read().items() if r}

    def source(self, name: str, cache: str, url: str) -> int:
        return add_source(self.con, name, file_version(Cache(self.raw, cache).path), url)

    def fill(self, work_id: int, **values) -> None:
        for column, value in values.items():
            if value not in (None, ""):
                # OR IGNORE: two of our works can resolve to one external record, whose ids are unique.
                self.con.execute(f"UPDATE OR IGNORE work SET {column} = ? WHERE work_id = ? AND {column} IS NULL", (value, work_id))

    def venue(self, work_id: int, name: str | None, issn_l: str | None, openalex_id: str | None, publisher: str | None) -> None:
        if not name:
            return
        con = self.con
        current = con.execute("SELECT venue_id FROM work WHERE work_id = ?", (work_id,)).fetchone()[0]
        known = con.execute("SELECT venue_id FROM venue WHERE openalex_id = ? OR issn_l = ?", (openalex_id, issn_l)).fetchone()
        target = current or (known and known[0])
        if target is None:
            row = con.execute("SELECT venue_id FROM venue WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
            target = row[0] if row else con.execute("INSERT INTO venue (name) VALUES (?)", (name,)).lastrowid
        if current is None:
            con.execute("UPDATE work SET venue_id = ? WHERE work_id = ?", (target, work_id))
        same_name = con.execute("SELECT 1 FROM venue WHERE venue_id = ? AND name = ? COLLATE NOCASE", (target, name)).fetchone()
        if same_name:
            con.execute("UPDATE OR IGNORE venue SET issn_l = coalesce(issn_l, ?), openalex_id = coalesce(openalex_id, ?) WHERE venue_id = ?", (issn_l, openalex_id, target))
            if publisher:
                con.execute("INSERT OR IGNORE INTO publisher (name) VALUES (?)", (publisher,))
                con.execute("UPDATE venue SET publisher_id = coalesce(publisher_id, (SELECT publisher_id FROM publisher WHERE name = ?)) WHERE venue_id = ?", (publisher, target))

    def institution(self, i: dict, places: dict) -> int:
        con, openalex_id = self.con, short_id(i["id"])
        found = con.execute("SELECT organisation_id FROM institution WHERE openalex_id = ? OR ror = ?", (openalex_id, i.get("ror"))).fetchone()
        if found:
            return found[0]
        place = ((places.get(i.get("ror")) or {}).get("locations") or [{}])[0].get("geonames_details") or {}
        code = place.get("country_code") or i.get("country_code")
        if code:
            con.execute("INSERT OR IGNORE INTO country (iso2, name) VALUES (?,?)", (code, place.get("country_name") or code))
        organisation = con.execute("INSERT INTO organisation (name) VALUES (?)", (i["display_name"],)).lastrowid
        con.execute("INSERT INTO institution (organisation_id, ror, openalex_id, institution_type, city, country_iso2, latitude, longitude) VALUES (?,?,?,?,?,?,?,?)",
                    (organisation, i.get("ror"), openalex_id, i["type"] if i.get("type") in INSTITUTION_TYPES else "other" if i.get("type") else None,
                     place.get("name"), code, place.get("lat"), place.get("lng")))
        return organisation

    def author(self, a: dict) -> int:
        con, person = self.con, a.get("author") or {}
        name = person.get("display_name") or a.get("raw_author_name")
        if not name or self.suppressions.blocks("author", openalex_author_keys(a)):
            return con.execute("INSERT INTO author (display_name) VALUES (?)", (ERASED if a.keys() <= {"author_position"} or name else "(unnamed)",)).lastrowid
        openalex_id, orcid = short_id(person.get("id")), orcid_id(person.get("orcid"))
        # OpenAlex can split one person over several ids; a shared ORCID joins them.
        found = con.execute("SELECT author_id FROM author WHERE openalex_id = ? OR orcid = ? ORDER BY openalex_id IS NOT ?", (openalex_id, orcid, openalex_id)).fetchone()
        author_id = found[0] if found else con.execute("INSERT INTO author (display_name, orcid, openalex_id) VALUES (?,?,?)", (name, orcid, openalex_id)).lastrowid
        display = con.execute("SELECT display_name FROM author WHERE author_id = ?", (author_id,)).fetchone()[0]
        for variant in {name, a.get("raw_author_name")} - {None, "", display}:
            con.execute("INSERT OR IGNORE INTO author_name_variant (author_id, name) VALUES (?,?)", (author_id, variant))
        return author_id

    def authorships(self, work_id: int, people: list[dict], places: dict, dataset_id: int) -> None:
        con = self.con
        for order, a in enumerate(people, start=1):
            author_id = self.author(a)
            if not con.execute("INSERT OR IGNORE INTO authorship (work_id, author_id, author_order, is_corresponding) VALUES (?,?,?,?)",
                               (work_id, author_id, order, int(bool(a.get("is_corresponding"))))).rowcount:
                self.report["authors_listed_twice"].append({"work_id": work_id})
                continue
            if con.execute("SELECT display_name FROM author WHERE author_id = ?", (author_id,)).fetchone()[0] == ERASED:
                continue
            institutions = {i["id"]: i for i in a.get("institutions") or [] if i.get("id")}
            for aff in a.get("affiliations") or []:
                text = (aff.get("raw_affiliation_string") or "").strip()
                if not text:
                    continue
                con.execute("INSERT OR IGNORE INTO raw_affiliation (text) VALUES (?)", (text,))
                raw_id = con.execute("SELECT raw_affiliation_id FROM raw_affiliation WHERE text = ?", (text,)).fetchone()[0]
                con.execute("INSERT OR IGNORE INTO authorship_affiliation (work_id, author_id, raw_affiliation_id) VALUES (?,?,?)", (work_id, author_id, raw_id))
                for i in aff.get("institution_ids") or []:
                    if i in institutions:
                        con.execute("INSERT OR IGNORE INTO raw_affiliation_institution (raw_affiliation_id, organisation_id, source_dataset_id) VALUES (?,?,?)",
                                    (raw_id, self.institution(institutions[i], places), dataset_id))

    def topics(self, work_id: int, topics: list[dict]) -> None:
        con = self.con
        for t in topics:
            parent = None
            for level in ("domain", "field", "subfield"):
                row_id, name = int(short_id(t[level]["id"])), t[level]["display_name"]
                columns = f"topic_{level}_id, name" + (f", topic_{parent[0]}_id" if parent else "")
                con.execute(f"INSERT OR IGNORE INTO topic_{level} ({columns}) VALUES ({', '.join('?' * (2 + bool(parent)))})", (row_id, name, *([parent[1]] if parent else [])))
                parent = (level, row_id)
            topic_id = int(short_id(t["id"])[1:])
            con.execute("INSERT OR IGNORE INTO topic (topic_id, topic_subfield_id, openalex_id, name) VALUES (?,?,?,?)", (topic_id, parent[1], short_id(t["id"]), t["display_name"]))
            con.execute("INSERT OR IGNORE INTO work_topic (work_id, topic_id, score) VALUES (?,?,?)", (work_id, topic_id, t.get("score")))

    def openalex(self) -> int:
        records = self.cached("openalex")
        if not records:
            return 0
        places = self.cached("ror")
        dataset = self.source("OpenAlex", "openalex", "https://openalex.org")
        if places:
            self.source("ROR", "ror", "https://ror.org")
        con, by_id, n = self.con, {}, 0
        for doi, r in records.items():
            work_id = self.works.get(doi)
            if work_id is None:
                continue
            n += 1
            by_id[short_id(r["id"])] = work_id
            biblio, access = r.get("biblio") or {}, r.get("open_access") or {}
            pages = "-".join(dict.fromkeys(x for x in (biblio.get("first_page"), biblio.get("last_page")) if x))
            self.fill(work_id, openalex_id=short_id(r["id"]), pmid=short_id((r.get("ids") or {}).get("pmid")), work_type=r.get("type"), language=r.get("language"),
                      volume=biblio.get("volume"), issue=biblio.get("issue"), pages=pages, oa_status=access.get("oa_status"), oa_url=access.get("oa_url"))
            source = (r.get("primary_location") or {}).get("source") or {}
            self.venue(work_id, source.get("display_name"), source.get("issn_l"), short_id(source.get("id")), source.get("host_organization_name"))
            self.authorships(work_id, r.get("authorships") or [], places, dataset)
            self.topics(work_id, r.get("topics") or [])
            con.execute("INSERT OR IGNORE INTO work_citation_total (work_id, source_dataset_id, citations) VALUES (?,?,?)", (work_id, dataset, r["cited_by_count"]))
            con.executemany("INSERT OR IGNORE INTO work_citation_count (work_id, year, citations, source_dataset_id) VALUES (?,?,?,?)",
                            [(work_id, c["year"], c["cited_by_count"], dataset) for c in r.get("counts_by_year") or []])
        for doi, r in records.items():
            for cited in r.get("referenced_works") or []:
                citing, cited = self.works.get(doi), by_id.get(short_id(cited))
                if citing and cited and citing != cited:
                    con.execute("INSERT OR IGNORE INTO citation (citing_work_id, cited_work_id) VALUES (?,?)", (citing, cited))
        return n

    def crossref(self) -> int:
        records = {d: r for d, r in self.cached("crossref").items() if d in self.works}
        if records:
            self.source("Crossref", "crossref", "https://www.crossref.org")
        for doi, r in records.items():
            work_id = self.works[doi]
            self.fill(work_id, work_type=r.get("type"), volume=r.get("volume"), issue=r.get("issue"), pages=r.get("page"))
            self.venue(work_id, next(iter(r.get("container-title") or []), None), None, None, r.get("publisher"))
        return len(records)

    def datacite(self) -> int:
        records = {d: r for d, r in self.cached("datacite").items() if d in self.works}
        if records:
            self.source("DataCite", "datacite", "https://datacite.org")
        for doi, r in records.items():
            self.fill(self.works[doi], work_type=(r.get("types") or {}).get("resourceTypeGeneral"), language=r.get("language"))
            publisher = r.get("publisher")
            self.venue(self.works[doi], publisher.get("name") if isinstance(publisher, dict) else publisher, None, None, None)
        return len(records)

    def pageviews(self) -> int:
        articles = dict(self.con.execute("SELECT url, wikipedia_article_id FROM wikipedia_article"))
        records = {u: r for u, r in self.cached("pageviews").items() if u in articles}
        if records:
            dataset = self.source("Wikimedia pageviews", "pageviews", "https://wikimedia.org")
            self.con.executemany("INSERT INTO wikipedia_pageview (wikipedia_article_id, year, views, source_dataset_id) VALUES (?,?,?,?)",
                                 [(articles[u], int(y), v, dataset) for u, r in records.items() for y, v in r.items()])
        return len(records)

    def load(self) -> Counter:
        return Counter({"OpenAlex works": self.openalex(), "Crossref works": self.crossref(), "DataCite works": self.datacite(),
                        "Wikipedia articles with views": self.pageviews()})
