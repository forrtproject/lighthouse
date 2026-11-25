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
import urllib.parse
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable


DOI_PREFIXES = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    raw = urllib.parse.unquote(str(value).strip())
    # Accept a DOI resolver URL exactly as a user would paste it. Strip URL
    # query/fragment material without applying that rule to bare DOI strings,
    # whose suffix grammar is intentionally broad.
    if re.match(r"^https?://(?:dx\.)?doi\.org/", raw, re.I):
        parsed = urllib.parse.urlsplit(raw)
        raw = parsed.path.lstrip("/")
    doi = DOI_PREFIXES.sub("", raw).strip().lower().rstrip(".,;")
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
CREATE TABLE IF NOT EXISTS source_snapshots (
  source_id TEXT PRIMARY KEY REFERENCES sources(source_id),
  version TEXT NOT NULL,
  sha256 TEXT,
  row_count INTEGER,
  retrieved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pipeline_runs (
  run_id TEXT PRIMARY KEY,
  started_at TEXT NOT NULL,
  parameters TEXT
);
-- Explicit many-to-many crosswalk. No uniqueness on either endpoint: one
-- relationship can contain many effects, one effect can be referenced by many
-- source records, and ambiguous candidates are kept side by side.
CREATE TABLE IF NOT EXISTS crosswalk_links (
  link_id TEXT PRIMARY KEY,
  left_type TEXT NOT NULL CHECK (left_type IN ('flora_relationship','fred_effect','observatory_record')),
  left_id TEXT NOT NULL,
  right_type TEXT NOT NULL CHECK (right_type IN ('flora_relationship','fred_effect','observatory_record')),
  right_id TEXT NOT NULL,
  link_kind TEXT NOT NULL CHECK (link_kind IN ('same_effect','part_of')),
  method TEXT NOT NULL,
  confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
  status TEXT NOT NULL CHECK (status IN ('accepted','quarantined','rejected')),
  reason TEXT NOT NULL,
  evidence TEXT NOT NULL,
  flora_version TEXT,
  fred_release TEXT,
  observatory_snapshot TEXT,
  run_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (left_type, left_id, right_type, right_id, link_kind, method)
);
CREATE TABLE IF NOT EXISTS validation_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  field_name TEXT,
  observed_value TEXT,
  severity TEXT NOT NULL CHECK (severity IN ('reject','flag','info')),
  message TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quarantine_records (
  quarantine_id TEXT PRIMARY KEY,
  subject_type TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  rule_ids TEXT,
  evidence TEXT,
  status TEXT NOT NULL CHECK (status IN ('quarantined','released','rejected')),
  run_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decision_history (
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
  subject_type TEXT NOT NULL CHECK (subject_type IN ('crosswalk_link','quarantine_record')),
  subject_id TEXT NOT NULL,
  action TEXT NOT NULL,
  status_before TEXT,
  status_after TEXT NOT NULL,
  actor TEXT NOT NULL,
  rationale TEXT NOT NULL,
  evidence TEXT,
  run_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS validation_events_append_only_u BEFORE UPDATE ON validation_events
BEGIN SELECT RAISE(ABORT, 'validation_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS validation_events_append_only_d BEFORE DELETE ON validation_events
BEGIN SELECT RAISE(ABORT, 'validation_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decision_history_append_only_u BEFORE UPDATE ON decision_history
BEGIN SELECT RAISE(ABORT, 'decision_history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decision_history_append_only_d BEFORE DELETE ON decision_history
BEGIN SELECT RAISE(ABORT, 'decision_history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS crosswalk_links_no_delete BEFORE DELETE ON crosswalk_links
BEGIN SELECT RAISE(ABORT, 'crosswalk links are retired by decision, never deleted'); END;
CREATE TRIGGER IF NOT EXISTS crosswalk_links_immutable BEFORE UPDATE OF
  link_id, left_type, left_id, right_type, right_id, link_kind, method, confidence,
  reason, evidence, flora_version, fred_release, observatory_snapshot, run_id, created_at
  ON crosswalk_links
BEGIN SELECT RAISE(ABORT, 'crosswalk link evidence is immutable; record a decision instead'); END;
CREATE TRIGGER IF NOT EXISTS crosswalk_links_status_guard BEFORE UPDATE OF status ON crosswalk_links
WHEN NEW.status IS NOT (SELECT status_after FROM decision_history
  WHERE subject_type = 'crosswalk_link' AND subject_id = NEW.link_id
  ORDER BY decision_id DESC LIMIT 1)
BEGIN SELECT RAISE(ABORT, 'status change requires a decision_history entry'); END;
CREATE TRIGGER IF NOT EXISTS quarantine_status_guard BEFORE UPDATE OF status ON quarantine_records
WHEN NEW.status IS NOT (SELECT status_after FROM decision_history
  WHERE subject_type = 'quarantine_record' AND subject_id = NEW.quarantine_id
  ORDER BY decision_id DESC LIMIT 1)
BEGIN SELECT RAISE(ABORT, 'status change requires a decision_history entry'); END;
CREATE TRIGGER IF NOT EXISTS quarantine_no_delete BEFORE DELETE ON quarantine_records
BEGIN SELECT RAISE(ABORT, 'quarantine records are closed by decision, never deleted'); END;
CREATE INDEX IF NOT EXISTS idx_crosswalk_left ON crosswalk_links(left_type, left_id);
CREATE INDEX IF NOT EXISTS idx_crosswalk_right ON crosswalk_links(right_type, right_id);
CREATE INDEX IF NOT EXISTS idx_validation_entity ON validation_events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_quarantine_subject ON quarantine_records(subject_type, subject_id);
CREATE INDEX IF NOT EXISTS idx_decisions_subject ON decision_history(subject_type, subject_id);
CREATE INDEX IF NOT EXISTS idx_authorships_person ON authorships(person_id);
CREATE INDEX IF NOT EXISTS idx_affiliations_org ON affiliations(organization_id);
CREATE INDEX IF NOT EXISTS idx_relationships_original ON relationships(original_work_id);
CREATE INDEX IF NOT EXISTS idx_relationships_report ON relationships(report_work_id);
CREATE INDEX IF NOT EXISTS idx_effects_original ON effect_records(original_work_id);
CREATE INDEX IF NOT EXISTS idx_effects_report ON effect_records(report_work_id);
CREATE INDEX IF NOT EXISTS idx_observatory_original ON observatory_records(original_work_id);
CREATE INDEX IF NOT EXISTS idx_observatory_report ON observatory_records(report_work_id);
CREATE INDEX IF NOT EXISTS idx_effects_legacy ON effect_records(effect_id);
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


NO_RANKING_WARNING = (
    "Coverage describes only the records imported into this Lighthouse build. It is not a complete "
    "career, institutional, or publication record, and it must not be used to rank, score, or "
    "evaluate people or institutions. Citation and attention counts are context, not rigor."
)
OVERLAP_WARNING = (
    "Source counts overlap (the Observatory re-publishes FReD and FLoRA records) and are not "
    "additive. Unique effect-level units merge records only through accepted crosswalk links; "
    "quarantined candidates are never merged and are reported separately."
)
EFFECT_TYPES = ("fred_effect", "observatory_record")


def _ids_param(ids: Iterable[str]) -> str:
    return json.dumps(sorted(set(ids)))


def coverage(conn: sqlite3.Connection, work_ids: Iterable[str], scope: str) -> dict[str, Any]:
    """Overlap-safe coverage metadata for any set of works (DOI, author, institution)."""
    works = _ids_param(work_ids)

    def ids(query: str) -> set[str]:
        return {row[0] for row in conn.execute(query, (works, works))}

    rels = ids("""SELECT relationship_id FROM relationships
                  WHERE original_work_id IN (SELECT value FROM json_each(?))
                     OR report_work_id IN (SELECT value FROM json_each(?))""")
    effects = ids("""SELECT effect_uid FROM effect_records
                     WHERE original_work_id IN (SELECT value FROM json_each(?))
                        OR report_work_id IN (SELECT value FROM json_each(?))""")
    obs = ids("""SELECT record_id FROM observatory_records
                 WHERE original_work_id IN (SELECT value FROM json_each(?))
                    OR report_work_id IN (SELECT value FROM json_each(?))""")
    members = {"flora_relationship": rels, "fred_effect": effects, "observatory_record": obs}
    every = _ids_param(rels | effects | obs)

    excluded: dict[str, set[str]] = {k: set() for k in members}
    for subject_type, subject_id in conn.execute(
            """SELECT subject_type, subject_id FROM quarantine_records
               WHERE reason = 'validation_reject' AND status IN ('quarantined','rejected')
                 AND subject_id IN (SELECT value FROM json_each(?))""", (every,)):
        if subject_id in members.get(subject_type, set()):
            excluded[subject_type].add(subject_id)

    links = rows_as_dicts(conn.execute(
        """SELECT link_id, left_type, left_id, right_type, right_id, link_kind, status
           FROM crosswalk_links
           WHERE left_id IN (SELECT value FROM json_each(?))
              OR right_id IN (SELECT value FROM json_each(?))""", (every, every)))
    in_scope = lambda t, i: i in members.get(t, set())  # noqa: E731
    counted = lambda t, i: in_scope(t, i) and i not in excluded[t]  # noqa: E731

    crosswalk_counts: dict[str, int] = {}
    for link in links:
        key = f"{link['link_kind']}_{link['status']}"
        crosswalk_counts[key] = crosswalk_counts.get(key, 0) + 1

    # Union-find over counted effect-level records, merging accepted links only.
    parent: dict[tuple[str, str], tuple[str, str]] = {}
    for t in EFFECT_TYPES:
        for i in members[t] - excluded[t]:
            parent[(t, i)] = (t, i)

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    outside_scope = 0
    candidate_targets: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for link in links:
        if link["link_kind"] != "same_effect":
            continue
        a, b = (link["left_type"], link["left_id"]), (link["right_type"], link["right_id"])
        if not (counted(*a) and counted(*b)):
            if link["status"] == "accepted" and not (in_scope(*a) and in_scope(*b)):
                outside_scope += 1
            continue
        if link["status"] == "accepted":
            parent[find(a)] = find(b)
        elif link["status"] == "quarantined":
            candidate_targets.setdefault(a, set()).add(b)

    components: dict[tuple[str, str], set[str]] = {}
    for node in parent:
        components.setdefault(find(node), set()).add(node[0])
    composition = {"fred_only": 0, "observatory_only": 0, "fred_and_observatory": 0}
    for kinds in components.values():
        if kinds == {"fred_effect"}:
            composition["fred_only"] += 1
        elif kinds == {"observatory_record"}:
            composition["observatory_only"] += 1
        else:
            composition["fred_and_observatory"] += 1
    unique_units = len(components)
    # Lower bound: every still-unmerged record with a candidate could collapse
    # into one existing unit (a record matches at most one effect).
    mergeable = sum(1 for node, targets in candidate_targets.items()
                    if components.get(find(node)) == {"observatory_record"}
                    and any(find(t) != find(node) for t in targets))

    contained = {link["right_id"] for link in links
                 if link["link_kind"] == "part_of" and link["status"] == "accepted"
                 and counted(link["left_type"], link["left_id"])}
    effect_level_in_rel = {link["left_id"] for link in links
                           if link["link_kind"] == "part_of" and link["status"] == "accepted"}

    missing_side = {}
    for t, table, key in (("flora_relationship", None, None),
                          ("fred_effect", "effect_records", "effect_uid"),
                          ("observatory_record", "observatory_records", "record_id")):
        if table is None:
            query = """SELECT COUNT(*) FROM relationships WHERE relationship_id IN (SELECT value FROM json_each(?))
                       AND (original_work_id IS NULL OR report_work_id IS NULL)"""
        else:
            query = f"""SELECT COUNT(*) FROM {table} WHERE {key} IN (SELECT value FROM json_each(?))
                        AND (original_doi IS NULL OR report_doi IS NULL)"""
        missing_side[t] = conn.execute(query, (_ids_param(members[t]),)).fetchone()[0]
    no_upstream = conn.execute(
        """SELECT COUNT(*) FROM observatory_records WHERE record_id IN (SELECT value FROM json_each(?))
           AND upstream_effect_id IS NULL""", (_ids_param(obs),)).fetchone()[0]

    severities = {row[0]: row[1] for row in conn.execute(
        """SELECT severity, COUNT(*) FROM validation_events
           WHERE entity_id IN (SELECT value FROM json_each(?)) GROUP BY severity""", (every,))}

    return {
        "scope": scope,
        "source_counts": {"flora_relationships": len(rels), "fred_effects": len(effects),
                          "observatory_records": len(obs)},
        "source_counts_are_additive": False,
        "unique_effect_level_units": {
            "count": unique_units, **composition,
            "method": "connected components of non-excluded FReD/Observatory records over accepted same_effect links",
            "range_if_unresolved_candidates_resolved": [unique_units - mergeable, unique_units],
            "accepted_links_reaching_outside_scope": outside_scope,
        },
        "relationship_level": {
            "flora_relationships": len(rels) - len(excluded["flora_relationship"]),
            "with_effect_level_records": len(contained & (rels - excluded["flora_relationship"])),
            "without_effect_level_records": len((rels - excluded["flora_relationship"]) - contained),
            "note": "FLoRA relationships are paper-pair evidence; they are a different level from effects and are never added to effect counts.",
        },
        "crosswalk_links": crosswalk_counts,
        "unresolved": {
            "quarantined_links": sum(1 for l in links if l["status"] == "quarantined"),
            "records_with_unresolved_same_effect_candidates": len(candidate_targets),
            "observatory_records_that_may_duplicate_fred": mergeable,
        },
        "excluded": {"validation_rejected": {k: len(v) for k, v in excluded.items()}},
        "missing": {
            "records_missing_a_doi_side": missing_side,
            "observatory_records_without_upstream_id": no_upstream,
            "effect_level_records_not_in_a_flora_relationship":
                len({i for t in EFFECT_TYPES for i in members[t]} - effect_level_in_rel),
        },
        "validation_findings": {s: severities.get(s, 0) for s in ("reject", "flag", "info")},
        "warnings": [OVERLAP_WARNING, NO_RANKING_WARNING],
    }


def attach_crosswalk(conn: sqlite3.Connection, records: list[dict[str, Any]], key: str) -> None:
    """Annotate raw records with every crosswalk link and quarantine touching them."""
    record_ids = _ids_param(r[key] for r in records)
    links: dict[str, list[dict[str, Any]]] = {}
    for link in rows_as_dicts(conn.execute(
            """SELECT link_id, left_type, left_id, right_type, right_id, link_kind, method,
                      confidence, status, reason FROM crosswalk_links
               WHERE left_id IN (SELECT value FROM json_each(?))
                  OR right_id IN (SELECT value FROM json_each(?))
               ORDER BY status, confidence DESC""", (record_ids, record_ids))):
        links.setdefault(link["left_id"], []).append(link)
        if link["right_id"] != link["left_id"]:
            links.setdefault(link["right_id"], []).append(link)
    quarantines: dict[str, list[dict[str, Any]]] = {}
    for q in rows_as_dicts(conn.execute(
            """SELECT quarantine_id, subject_id, reason, rule_ids, status FROM quarantine_records
               WHERE subject_id IN (SELECT value FROM json_each(?))""", (record_ids,))):
        quarantines.setdefault(q["subject_id"], []).append(q)
    for record in records:
        record["crosswalk"] = links.get(record[key], [])
        record["quarantine"] = quarantines.get(record[key], [])


def _canonical_outcome(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    aliases = {
        "success": "success", "successful": "success",
        "failure": "failure", "failed": "failure",
        "inconclusive": "inconclusive", "mixed": "mixed",
        "reversal": "reversal", "uninformative": "uninformative",
        "descriptive only": "descriptive_only",
        "statistically successful but flawed": "qualified_success",
    }
    return aliases.get(text, text)


def _number(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def paper_evidence_summary(work: dict[str, Any], authors: list[dict[str, Any]],
                           relationships: list[dict[str, Any]], effects: list[dict[str, Any]],
                           observatory: list[dict[str, Any]]) -> dict[str, Any]:
    """User-facing synthesis that keeps source judgments and granularity visible."""
    work_id, doi = work["work_id"], work["doi"]
    role_counts = Counter()
    source_outcomes: dict[str, Counter] = {
        "FLoRA": Counter(), "FReD": Counter(), "Observatory": Counter(),
    }
    claims = Counter()
    initiatives = Counter()
    linked: dict[str, dict[str, Any]] = {}

    def add_linked(row: dict[str, Any], source: str, outcome: Any,
                   sample_size: Any = None, initiative: Any = None) -> None:
        if row.get("original_work_id") == work_id:
            role_counts["original"] += 1
            other_doi, other_title, direction = row.get("report_doi"), row.get("report_title"), "replication_or_reproduction_report"
        elif row.get("report_work_id") == work_id:
            role_counts["report"] += 1
            other_doi, other_title, direction = row.get("original_doi"), row.get("original_title"), "target_original"
        else:
            return
        key = other_doi or f"unidentified:{direction}"
        entry = linked.setdefault(key, {
            "doi": other_doi, "title": other_title, "direction": direction,
            "source_record_counts": Counter(), "source_outcomes": {},
            "sample_sizes": [], "initiatives": set(),
        })
        entry["source_record_counts"][source] += 1
        if outcome:
            raw = str(outcome).strip()
            source_outcomes[source][raw] += 1
            entry["source_outcomes"].setdefault(source, Counter())[raw] += 1
        n = _number(sample_size)
        if n is not None and n >= 0:
            entry["sample_sizes"].append(n)
        if initiative:
            entry["initiatives"].add(str(initiative))
            initiatives[str(initiative)] += 1

    for row in relationships:
        add_linked(row, "FLoRA", row.get("outcome_replication") or row.get("outcome"))
    for row in effects:
        if row.get("description"):
            claims[str(row["description"]).strip()] += 1
        add_linked(row, "FReD", row.get("reported_success"), row.get("report_n"))
    for row in observatory:
        if row.get("description"):
            claims[str(row["description"]).strip()] += 1
        add_linked(row, "Observatory", row.get("result"), row.get("report_n"), row.get("initiative_tag"))

    linked_rows = []
    disagreements = []
    for entry in linked.values():
        sample_sizes = entry.pop("sample_sizes")
        entry["source_record_counts"] = dict(entry["source_record_counts"])
        entry["source_outcomes"] = {source: dict(counts) for source, counts in entry["source_outcomes"].items()}
        entry["initiatives"] = sorted(entry["initiatives"])
        entry["sample_size_summary"] = ({
            "rows_with_n": len(sample_sizes), "minimum": min(sample_sizes),
            "maximum": max(sample_sizes), "sum_across_rows": sum(sample_sizes),
        } if sample_sizes else None)
        canonical = {
            _canonical_outcome(outcome)
            for counts in entry["source_outcomes"].values() for outcome in counts
            if _canonical_outcome(outcome)
        }
        if len(canonical) > 1:
            disagreements.append({
                "doi": entry["doi"], "title": entry["title"],
                "canonical_outcomes": sorted(canonical),
                "source_outcomes": entry["source_outcomes"],
            })
        linked_rows.append(entry)
    linked_rows.sort(key=lambda item: (item["direction"], item.get("doi") or ""))

    computation = [r["outcome_computation"] for r in relationships if r.get("outcome_computation")]
    robustness = [r["outcome_robustness"] for r in relationships if r.get("outcome_robustness")]
    overlap = [e["author_overlap_pct"] for e in effects if e.get("author_overlap_pct")]
    prereg = [v for e in effects for v in (e.get("original_preregistration"), e.get("report_preregistration")) if v]
    original_reports = {e["doi"] for e in linked_rows if e["direction"] == "replication_or_reproduction_report" and e["doi"]}
    dimensions = [
        {"name": "Replication evidence", "status": "available" if linked_rows else "not_available",
         "summary": f"{len(original_reports)} distinct linked report DOI(s); {len(relationships) + len(effects) + len(observatory)} source rows."},
        {"name": "Computational reproducibility", "status": "available" if computation else "not_available",
         "summary": ", ".join(map(str, computation)) if computation else "No computational-reproduction outcome is loaded for this DOI."},
        {"name": "Analytical robustness", "status": "available" if robustness else "not_available",
         "summary": ", ".join(map(str, robustness)) if robustness else "No robustness outcome is loaded for this DOI."},
        {"name": "Team independence", "status": "available" if overlap else "not_available",
         "summary": f"Author-overlap values: {', '.join(map(str, overlap))}%" if overlap else "No effect-level author-overlap measure is loaded for this DOI."},
        {"name": "Transparency", "status": "available" if prereg else "not_available",
         "summary": f"{len(prereg)} preregistration link(s) in FReD." if prereg else "No preregistration field is populated for this DOI in FReD."},
        {"name": "Integrity annotations", "status": "not_integrated",
         "summary": "PubPeer, Retraction Watch, and Evidence Guide assertions are not yet joined to this dossier."},
    ]
    data_gaps = []
    if not authors:
        data_gaps.append("Author and publication-time affiliation metadata have not yet been resolved for this DOI.")
    if not effects:
        data_gaps.append("No FReD effect_uid is linked; the available effect/lab rows come from the Observatory snapshot.")
    if work.get("metadata_status") != "openalex-resolved":
        data_gaps.append("OpenAlex enrichment is pending for this DOI.")

    return {
        "roles": dict(role_counts),
        "claim_or_effect_labels": [{"label": label, "records": count} for label, count in claims.most_common(8)],
        "linked_works": linked_rows,
        "distinct_linked_report_dois": len(original_reports),
        "source_outcomes": {source: dict(counts) for source, counts in source_outcomes.items()},
        "outcome_disagreements": disagreements,
        "initiatives": dict(initiatives),
        "dimensions": dimensions,
        "data_gaps": data_gaps,
        "interpretation_warning": "These are source-described records and outcomes, not an overall verdict or rigor score.",
    }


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
            attach_crosswalk(conn, rels, "relationship_id")
            attach_crosswalk(conn, effects, "effect_uid")
            attach_crosswalk(conn, observatory, "record_id")
            work_dict = dict(work)
            return {"entity": work_dict, "authors": authors, "relationships": rels,
                    "effects": effects, "observatory_records": observatory,
                    "evidence_summary": paper_evidence_summary(work_dict, authors, rels, effects, observatory),
                    "assertions": assertions,
                    "denominator": len(rels),
                    "denominators": {"flora_relationships": len(rels),
                                     "fred_effects": len(effects),
                                     "observatory_records": len(observatory)},
                    "coverage": coverage(conn, [work_id], f"DOI {normalized} as original or report")}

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
                                     "observatory_records": len(observatory_ids)},
                    "coverage": coverage(conn, [w["work_id"] for w in works],
                                         f"{len(works)} imported work(s) authored by this person (OpenAlex authorships)")}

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
                                     "observatory_records": len(observatory_ids)},
                    "coverage": coverage(conn, [w["work_id"] for w in works],
                                         f"{len(works)} imported work(s) with a work-time affiliation to this institution")}

    def crosswalk_summary(self) -> dict[str, Any]:
        if not self.available:
            return {}
        with closing(connect(self.path)) as conn:
            by_method = rows_as_dicts(conn.execute(
                """SELECT link_kind, method, status, COUNT(*) AS links,
                          ROUND(AVG(confidence), 3) AS mean_confidence
                   FROM crosswalk_links GROUP BY link_kind, method, status
                   ORDER BY link_kind, method, status"""))
            upstream = rows_as_dicts(conn.execute(
                """SELECT status, reason, COUNT(*) AS records FROM crosswalk_links
                   WHERE method = 'upstream_effect_id+doi_pair' GROUP BY status, reason"""))
            snapshots = rows_as_dicts(conn.execute("SELECT * FROM source_snapshots ORDER BY source_id"))
            queue = rows_as_dicts(conn.execute(
                """SELECT subject_type, reason, status, COUNT(*) AS records FROM quarantine_records
                   GROUP BY subject_type, reason, status ORDER BY records DESC"""))
            findings = rows_as_dicts(conn.execute(
                """SELECT source_id, severity, rule_id, COUNT(*) AS events FROM validation_events
                   GROUP BY source_id, severity, rule_id ORDER BY source_id, severity, events DESC"""))
            return {"by_method": by_method, "upstream_id_validation": upstream,
                    "source_snapshots": snapshots, "quarantine_queue": queue,
                    "validation_findings": findings, "warnings": [OVERLAP_WARNING]}

    def crosswalk_links(self, status: str | None = None, method: str | None = None,
                        record_id: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        if not self.available:
            return []
        clauses, params = [], []
        if status:
            clauses.append("status = ?"); params.append(status)
        if method:
            clauses.append("method = ?"); params.append(method)
        if record_id:
            clauses.append("(left_id = ? OR right_id = ?)"); params += [record_id, record_id]
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with closing(connect(self.path)) as conn:
            rows = rows_as_dicts(conn.execute(
                f"SELECT * FROM crosswalk_links {where} ORDER BY left_id, method, confidence DESC LIMIT ? OFFSET ?",
                (*params, max(1, min(limit, 1000)), max(0, offset))))
        for row in rows:
            row["evidence"] = json.loads(row["evidence"])
        return rows

    def decisions(self, subject_type: str, subject_id: str) -> list[dict[str, Any]]:
        if not self.available:
            return []
        with closing(connect(self.path)) as conn:
            return rows_as_dicts(conn.execute(
                """SELECT * FROM decision_history WHERE subject_type = ? AND subject_id = ?
                   ORDER BY decision_id""", (subject_type, subject_id)))

    def validation_events(self, entity_id: str) -> list[dict[str, Any]]:
        if not self.available:
            return []
        with closing(connect(self.path)) as conn:
            return rows_as_dicts(conn.execute(
                "SELECT * FROM validation_events WHERE entity_id = ? ORDER BY event_id", (entity_id,)))

    def search(self, query: str, limit: int = 12) -> dict[str, Any]:
        if not self.available or len(query.strip()) < 2:
            return {"works": [], "persons": [], "organizations": [], "exact_match": None}
        raw = query.strip()
        normalized = normalize_doi(raw)
        if re.match(r"^https?://(?:dx\.)?doi\.org/?$", raw, re.I):
            return {"works": [], "persons": [], "organizations": [], "exact_match": None,
                    "input_error": "That is only the DOI resolver address. Paste the complete URL, including 10.xxxx/…"}
        search_text = normalized or raw.lower()
        pattern = f"%{search_text}%"
        with closing(connect(self.path)) as conn:
            exact = None
            if normalized:
                row = conn.execute(
                    "SELECT doi, title, publication_year FROM works WHERE doi = ?", (normalized,)
                ).fetchone()
                exact = dict(row) if row else None
            return {
                "exact_match": exact,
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
