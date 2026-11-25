"""Normalized Lighthouse MVP store and read models.

The existing Lighthouse JSON remains the effect-map source.  This module adds a
separate, provenance-preserving graph for DOI, author, and institution dossiers.
It intentionally treats every imported value as a source assertion; resolution
decisions are explicit and reversible.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable


DOI_PREFIXES = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    doi = DOI_PREFIXES.sub("", str(value).strip()).strip().lower()
    if not doi or not doi.startswith("10.") or "/" not in doi:
        return None
    return doi


def short_openalex_id(value: str | None) -> str | None:
    if not value:
        return None
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def local_entity_id(kind: str, *parts: str) -> str:
    material = "|".join(p.strip().lower() for p in parts if p and p.strip())
    return f"local-{kind}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:16]}"


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  url TEXT,
  license TEXT,
  retrieved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS works (
  work_id TEXT PRIMARY KEY,
  doi TEXT UNIQUE,
  openalex_id TEXT UNIQUE,
  title TEXT,
  publication_year INTEGER,
  venue TEXT,
  work_type TEXT,
  cited_by_count INTEGER,
  is_open_access INTEGER,
  oa_url TEXT,
  metadata_status TEXT NOT NULL DEFAULT 'source-only'
);
CREATE TABLE IF NOT EXISTS persons (
  person_id TEXT PRIMARY KEY,
  openalex_id TEXT UNIQUE,
  orcid TEXT,
  display_name TEXT NOT NULL,
  resolution_method TEXT NOT NULL,
  resolution_confidence REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS organizations (
  organization_id TEXT PRIMARY KEY,
  openalex_id TEXT UNIQUE,
  ror TEXT,
  display_name TEXT NOT NULL,
  country_code TEXT,
  organization_type TEXT,
  resolution_method TEXT NOT NULL,
  resolution_confidence REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS authorships (
  work_id TEXT NOT NULL REFERENCES works(work_id),
  person_id TEXT NOT NULL REFERENCES persons(person_id),
  author_position INTEGER,
  is_corresponding INTEGER,
  raw_affiliation_strings TEXT,
  PRIMARY KEY (work_id, person_id)
);
CREATE TABLE IF NOT EXISTS affiliations (
  work_id TEXT NOT NULL REFERENCES works(work_id),
  person_id TEXT NOT NULL REFERENCES persons(person_id),
  organization_id TEXT NOT NULL REFERENCES organizations(organization_id),
  provenance_source_id TEXT NOT NULL REFERENCES sources(source_id),
  confidence REAL NOT NULL,
  PRIMARY KEY (work_id, person_id, organization_id)
);
CREATE TABLE IF NOT EXISTS relationships (
  relationship_id TEXT PRIMARY KEY,
  original_work_id TEXT REFERENCES works(work_id),
  report_work_id TEXT REFERENCES works(work_id),
  attempt_type TEXT,
  outcome TEXT,
  outcome_replication TEXT,
  outcome_computation TEXT,
  outcome_robustness TEXT,
  evidence_quote TEXT,
  evidence_source TEXT,
  source_label TEXT,
  source_id TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE TABLE IF NOT EXISTS effect_records (
  effect_uid TEXT PRIMARY KEY,
  entry_id TEXT,
  effect_id TEXT,
  fred_id TEXT,
  original_work_id TEXT REFERENCES works(work_id),
  report_work_id TEXT REFERENCES works(work_id),
  original_doi TEXT,
  report_doi TEXT,
  original_reference TEXT,
  report_reference TEXT,
  report_url TEXT,
  original_study TEXT,
  report_study TEXT,
  discipline TEXT,
  tags TEXT,
  description TEXT,
  original_claim_text TEXT,
  original_claim_page TEXT,
  original_n TEXT,
  original_effect_value TEXT,
  original_effect_type TEXT,
  original_p_value TEXT,
  original_preregistration TEXT,
  report_n TEXT,
  report_effect_value TEXT,
  report_effect_type TEXT,
  report_p_value TEXT,
  report_preregistration TEXT,
  author_overlap TEXT,
  author_overlap_pct TEXT,
  reported_success TEXT,
  reported_success_quote TEXT,
  reported_success_quote_source TEXT,
  source_id TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE TABLE IF NOT EXISTS observatory_records (
  record_id TEXT PRIMARY KEY,
  snapshot_version TEXT NOT NULL,
  source_row_number INTEGER NOT NULL,
  upstream_effect_id TEXT,
  original_work_id TEXT REFERENCES works(work_id),
  report_work_id TEXT REFERENCES works(work_id),
  original_doi TEXT,
  report_doi TEXT,
  description TEXT,
  result TEXT,
  replication_type TEXT,
  original_n TEXT,
  original_effect_value TEXT,
  original_effect_type TEXT,
  original_effect_r TEXT,
  original_p_value TEXT,
  report_n TEXT,
  report_effect_value TEXT,
  report_effect_type TEXT,
  report_effect_r TEXT,
  report_p_value TEXT,
  field TEXT,
  discipline TEXT,
  subdiscipline TEXT,
  tags TEXT,
  initiative_tag TEXT,
  validation_status TEXT,
  validated_person TEXT,
  source_label TEXT,
  explanation TEXT,
  confidence TEXT,
  ai_version TEXT,
  source_id TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE TABLE IF NOT EXISTS source_assertions (
  assertion_id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT NOT NULL REFERENCES sources(source_id),
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  field_name TEXT NOT NULL,
  asserted_value TEXT,
  retrieved_at TEXT NOT NULL,
  raw_payload TEXT,
  UNIQUE (source_id, entity_type, entity_id, field_name, asserted_value)
);
CREATE INDEX IF NOT EXISTS idx_authorships_person ON authorships(person_id);
CREATE INDEX IF NOT EXISTS idx_affiliations_org ON affiliations(organization_id);
CREATE INDEX IF NOT EXISTS idx_relationships_original ON relationships(original_work_id);
CREATE INDEX IF NOT EXISTS idx_relationships_report ON relationships(report_work_id);
CREATE INDEX IF NOT EXISTS idx_effects_original ON effect_records(original_work_id);
CREATE INDEX IF NOT EXISTS idx_effects_report ON effect_records(report_work_id);
CREATE INDEX IF NOT EXISTS idx_observatory_original ON observatory_records(original_work_id);
CREATE INDEX IF NOT EXISTS idx_observatory_report ON observatory_records(report_work_id);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path: Path | str) -> sqlite3.Connection:
    conn = connect(path)
    conn.executescript(SCHEMA)
    return conn


def rows_as_dicts(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


class LighthouseStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    @property
    def available(self) -> bool:
        return self.path.exists()

    def _one(self, query: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
        if not self.available:
            return None
        with closing(connect(self.path)) as conn:
            row = conn.execute(query, params).fetchone()
            return dict(row) if row else None

    def overview(self) -> dict[str, int]:
        if not self.available:
            return {"works": 0, "relationships": 0, "effects": 0,
                    "observatory_records": 0, "persons": 0, "organizations": 0}
        with closing(connect(self.path)) as conn:
            return {
                name: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for name, table in {
                    "works": "works",
                    "relationships": "relationships",
                    "effects": "effect_records",
                    "observatory_records": "observatory_records",
                    "persons": "persons",
                    "organizations": "organizations",
                }.items()
            }

    def work(self, doi: str) -> dict[str, Any] | None:
        normalized = normalize_doi(doi)
        if not normalized or not self.available:
            return None
        with closing(connect(self.path)) as conn:
            work = conn.execute("SELECT * FROM works WHERE doi = ?", (normalized,)).fetchone()
            if not work:
                return None
            work_id = work["work_id"]
            authors = rows_as_dicts(conn.execute(
                """SELECT p.*, a.author_position, a.is_corresponding,
                          a.raw_affiliation_strings
                   FROM authorships a JOIN persons p USING(person_id)
                   WHERE a.work_id = ? ORDER BY a.author_position""",
                (work_id,),
            ))
            for author in authors:
                author["organizations"] = rows_as_dicts(conn.execute(
                    """SELECT o.*, f.confidence
                       FROM affiliations f JOIN organizations o USING(organization_id)
                       WHERE f.work_id = ? AND f.person_id = ?
                       ORDER BY o.display_name""",
                    (work_id, author["person_id"]),
                ))
            rels = rows_as_dicts(conn.execute(
                """SELECT r.*,
                          ow.doi AS original_doi, ow.title AS original_title,
                          rw.doi AS report_doi, rw.title AS report_title
                   FROM relationships r
                   LEFT JOIN works ow ON ow.work_id = r.original_work_id
                   LEFT JOIN works rw ON rw.work_id = r.report_work_id
                   WHERE r.original_work_id = ? OR r.report_work_id = ?
                   ORDER BY r.relationship_id""",
                (work_id, work_id),
            ))
            effects = rows_as_dicts(conn.execute(
                """SELECT e.*,
                          ow.title AS original_title,
                          rw.title AS report_title
                   FROM effect_records e
                   LEFT JOIN works ow ON ow.work_id = e.original_work_id
                   LEFT JOIN works rw ON rw.work_id = e.report_work_id
                   WHERE e.original_work_id = ? OR e.report_work_id = ?
                   ORDER BY e.effect_uid""",
                (work_id, work_id),
            ))
            observatory = rows_as_dicts(conn.execute(
                """SELECT o.*,
                          ow.title AS original_title,
                          rw.title AS report_title
                   FROM observatory_records o
                   LEFT JOIN works ow ON ow.work_id = o.original_work_id
                   LEFT JOIN works rw ON rw.work_id = o.report_work_id
                   WHERE o.original_work_id = ? OR o.report_work_id = ?
                   ORDER BY o.source_row_number""",
                (work_id, work_id),
            ))
            assertions = rows_as_dicts(conn.execute(
                """SELECT s.name AS source_name, sa.field_name, sa.asserted_value,
                          sa.retrieved_at
                   FROM source_assertions sa JOIN sources s USING(source_id)
                   WHERE sa.entity_type = 'work' AND sa.entity_id = ?
                   ORDER BY s.name, sa.field_name""",
                (work_id,),
            ))
            return {"entity": dict(work), "authors": authors, "relationships": rels,
                    "effects": effects, "observatory_records": observatory,
                    "assertions": assertions,
                    "denominator": len(rels),
                    "denominators": {"flora_relationships": len(rels),
                                     "fred_effects": len(effects),
                                     "observatory_records": len(observatory)}}

    def person(self, person_id: str) -> dict[str, Any] | None:
        if not self.available:
            return None
        with closing(connect(self.path)) as conn:
            person = conn.execute("SELECT * FROM persons WHERE person_id = ?", (person_id,)).fetchone()
            if not person:
                return None
            works = rows_as_dicts(conn.execute(
                """SELECT w.*, a.author_position
                   FROM authorships a JOIN works w USING(work_id)
                   WHERE a.person_id = ? ORDER BY w.publication_year DESC, w.title""",
                (person_id,),
            ))
            orgs = rows_as_dicts(conn.execute(
                """SELECT o.*, COUNT(DISTINCT f.work_id) AS work_count,
                          MIN(w.publication_year) AS first_year,
                          MAX(w.publication_year) AS last_year
                   FROM affiliations f JOIN organizations o USING(organization_id)
                   JOIN works w USING(work_id)
                   WHERE f.person_id = ? GROUP BY o.organization_id
                   ORDER BY work_count DESC, o.display_name""",
                (person_id,),
            ))
            relationship_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT r.relationship_id FROM relationships r
                   JOIN authorships a ON a.work_id IN (r.original_work_id, r.report_work_id)
                   WHERE a.person_id = ?""", (person_id,)
            )}
            effect_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT e.effect_uid FROM effect_records e
                   JOIN authorships a ON a.work_id IN (e.original_work_id, e.report_work_id)
                   WHERE a.person_id = ?""", (person_id,)
            )}
            observatory_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT o.record_id FROM observatory_records o
                   JOIN authorships a ON a.work_id IN (o.original_work_id, o.report_work_id)
                   WHERE a.person_id = ?""", (person_id,)
            )}
            roles = rows_as_dicts(conn.execute(
                """SELECT CASE WHEN a.work_id = r.original_work_id THEN 'original'
                                ELSE 'replication_or_reproduction' END AS evidence_role,
                          COUNT(DISTINCT r.relationship_id) AS relationship_count
                   FROM relationships r JOIN authorships a
                     ON a.work_id IN (r.original_work_id, r.report_work_id)
                   WHERE a.person_id = ? GROUP BY evidence_role""",
                (person_id,),
            ))
            return {"entity": dict(person), "works": works, "organizations": orgs,
                    "evidence_roles": roles, "denominator": len(relationship_ids),
                    "denominators": {"flora_relationships": len(relationship_ids),
                                     "fred_effects": len(effect_ids),
                                     "observatory_records": len(observatory_ids)}}

    def organization(self, organization_id: str) -> dict[str, Any] | None:
        if not self.available:
            return None
        with closing(connect(self.path)) as conn:
            org = conn.execute("SELECT * FROM organizations WHERE organization_id = ?", (organization_id,)).fetchone()
            if not org:
                return None
            people = rows_as_dicts(conn.execute(
                """SELECT p.*, COUNT(DISTINCT f.work_id) AS work_count
                   FROM affiliations f JOIN persons p USING(person_id)
                   WHERE f.organization_id = ? GROUP BY p.person_id
                   ORDER BY work_count DESC, p.display_name""",
                (organization_id,),
            ))
            works = rows_as_dicts(conn.execute(
                """SELECT DISTINCT w.* FROM affiliations f JOIN works w USING(work_id)
                   WHERE f.organization_id = ? ORDER BY w.publication_year DESC, w.title""",
                (organization_id,),
            ))
            relationship_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT r.relationship_id FROM relationships r JOIN affiliations f
                     ON f.work_id IN (r.original_work_id, r.report_work_id)
                   WHERE f.organization_id = ?""", (organization_id,)
            )}
            effect_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT e.effect_uid FROM effect_records e JOIN affiliations f
                     ON f.work_id IN (e.original_work_id, e.report_work_id)
                   WHERE f.organization_id = ?""", (organization_id,)
            )}
            observatory_ids = {row[0] for row in conn.execute(
                """SELECT DISTINCT o.record_id FROM observatory_records o JOIN affiliations f
                     ON f.work_id IN (o.original_work_id, o.report_work_id)
                   WHERE f.organization_id = ?""", (organization_id,)
            )}
            return {"entity": dict(org), "people": people, "works": works,
                    "denominator": len(relationship_ids),
                    "denominators": {"flora_relationships": len(relationship_ids),
                                     "fred_effects": len(effect_ids),
                                     "observatory_records": len(observatory_ids)}}

    def search(self, query: str, limit: int = 12) -> dict[str, list[dict[str, Any]]]:
        if not self.available or len(query.strip()) < 2:
            return {"works": [], "persons": [], "organizations": []}
        pattern = f"%{query.strip().lower()}%"
        with closing(connect(self.path)) as conn:
            return {
                "works": rows_as_dicts(conn.execute(
                    "SELECT doi, title, publication_year FROM works WHERE lower(title) LIKE ? OR lower(doi) LIKE ? LIMIT ?",
                    (pattern, pattern, limit),
                )),
                "persons": rows_as_dicts(conn.execute(
                    "SELECT person_id, display_name, orcid FROM persons WHERE lower(display_name) LIKE ? LIMIT ?",
                    (pattern, limit),
                )),
                "organizations": rows_as_dicts(conn.execute(
                    "SELECT organization_id, display_name, country_code FROM organizations WHERE lower(display_name) LIKE ? LIMIT ?",
                    (pattern, limit),
                )),
            }


def json_text(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
