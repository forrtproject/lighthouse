"""Build a DOI → author → institution Lighthouse slice from FLoRA and FReD.

This command is deliberately independent of the legacy Excel importer.  It
preserves the authoritative FLoRA relationship IDs, enriches DOI works through
OpenAlex, and records raw source assertions in SQLite.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import time
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lighthouse_crosswalk import FRED_RELEASE, build_crosswalk
from lighthouse_data import (
    init_db, json_text, local_entity_id, normalize_doi, short_openalex_id,
)
from lighthouse_validation import apply_review_ledger, record_findings, validate_record


FLORA_URL = "https://raw.githubusercontent.com/forrtproject/flora-validation/main/output/flora.csv"
FRED_URL = "https://zenodo.org/api/records/24475962/files/fred.csv/content"
OBSERVATORY_URL = "https://raw.githubusercontent.com/The-Metascience-Observatory/metascience-observatory-website/main/data/replications_database.csv"
OBSERVATORY_VERSION = "replications_database_2026_11_05_180641.csv"
OPENALEX_URL = "https://api.openalex.org/works"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": "FORRT-Lighthouse/0.1 (+https://forrt.org)",
        "Accept": "text/csv,application/json;q=0.9,*/*;q=0.1",
    })
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def load_csv(source: str, cache: Path, refresh: bool) -> list[dict[str, str]]:
    if source.startswith(("http://", "https://")):
        if refresh or not cache.exists():
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(fetch_bytes(source))
        raw = cache.read_bytes()
    else:
        raw = Path(source).read_bytes()
    text = raw.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


load_flora = load_csv


def clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if not text or text.upper() == "NA" else text


def as_year(value: Any) -> int | None:
    try:
        year = int(float(str(value)))
        return year if 1000 <= year <= 3000 else None
    except (TypeError, ValueError):
        return None


def work_id(doi: str) -> str:
    return local_entity_id("work", doi)


def upsert_source(conn, source_id: str, name: str, url: str, license_name: str, timestamp: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO sources(source_id,name,url,license,retrieved_at) VALUES(?,?,?,?,?)",
        (source_id, name, url, license_name, timestamp),
    )


def insert_work(conn, doi: str | None, title: str | None, year: int | None,
                venue: str | None, oa_url: str | None) -> str | None:
    if not doi:
        return None
    wid = work_id(doi)
    conn.execute(
        """INSERT INTO works(work_id,doi,title,publication_year,venue,oa_url)
           VALUES(?,?,?,?,?,?)
           ON CONFLICT(doi) DO UPDATE SET
             title=COALESCE(works.title,excluded.title),
             publication_year=COALESCE(works.publication_year,excluded.publication_year),
             venue=COALESCE(works.venue,excluded.venue),
             oa_url=COALESCE(works.oa_url,excluded.oa_url)""",
        (wid, doi, title, year, venue, oa_url),
    )
    return wid


def assertion(conn, source_id: str, entity_type: str, entity_id: str,
              field: str, value: Any, timestamp: str, payload: Any = None) -> None:
    rendered = json_text(value) if isinstance(value, (dict, list)) else (None if value is None else str(value))
    conn.execute(
        """INSERT OR IGNORE INTO source_assertions
           (source_id,entity_type,entity_id,field_name,asserted_value,retrieved_at,raw_payload)
           VALUES(?,?,?,?,?,?,?)""",
        (source_id, entity_type, entity_id, field, rendered, timestamp, json_text(payload)),
    )


def import_flora(conn, rows: list[dict[str, str]], timestamp: str, limit: int) -> set[str]:
    selected = rows if limit <= 0 else rows[:limit]
    dois: set[str] = set()
    for row in selected:
        doi_o, doi_r = normalize_doi(row.get("doi_o")), normalize_doi(row.get("doi_r"))
        owid = insert_work(conn, doi_o, clean(row.get("title_o")), as_year(row.get("year_o")),
                           clean(row.get("journal_o")), clean(row.get("oa_url_o")))
        rwid = insert_work(conn, doi_r, clean(row.get("title_r")), as_year(row.get("year_r")),
                           clean(row.get("journal_r")), clean(row.get("oa_url_r")))
        if doi_o:
            dois.add(doi_o)
        if doi_r:
            dois.add(doi_r)
        relation_id = clean(row.get("id")) or local_entity_id("relationship", doi_o or "", doi_r or "")
        conn.execute(
            """INSERT OR REPLACE INTO relationships(
                 relationship_id,original_work_id,report_work_id,attempt_type,outcome,
                 outcome_replication,outcome_computation,outcome_robustness,
                 evidence_quote,evidence_source,source_label,source_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (relation_id, owid, rwid, clean(row.get("type")), clean(row.get("outcome")),
             clean(row.get("outcome_replication")), clean(row.get("outcome_computation")),
             clean(row.get("outcome_robustness")), clean(row.get("outcome_quote")),
             clean(row.get("outcome_quote_source")), clean(row.get("source")), "flora"),
        )
        assertion(conn, "flora", "relationship", relation_id, "published_row", row, timestamp)
    return dois


def import_fred(conn, rows: list[dict[str, str]], timestamp: str, limit: int) -> set[str]:
    """Import effect-level FReD records without harmonizing source judgments."""
    selected = rows if limit <= 0 else rows[:limit]
    dois: set[str] = set()
    for row in selected:
        effect_uid = clean(row.get("effect_uid"))
        if not effect_uid:
            continue
        doi_o, doi_r = normalize_doi(row.get("doi_o")), normalize_doi(row.get("doi_r"))
        owid = insert_work(conn, doi_o, clean(row.get("title_o")), as_year(row.get("year_o")),
                           clean(row.get("journal_o")), None)
        rwid = insert_work(conn, doi_r, clean(row.get("title_r")), as_year(row.get("year_r")),
                           clean(row.get("journal_r")), clean(row.get("url_r")))
        if doi_o:
            dois.add(doi_o)
        if doi_r:
            dois.add(doi_r)
        values = (
            effect_uid, clean(row.get("entry_id")), clean(row.get("effect_id")), clean(row.get("fred_id")),
            owid, rwid, doi_o, doi_r, clean(row.get("ref_o")), clean(row.get("ref_r")),
            clean(row.get("url_r")), clean(row.get("study_o")), clean(row.get("study_r")),
            clean(row.get("discipline")), clean(row.get("tags")), clean(row.get("description")),
            clean(row.get("claim_text_o")), clean(row.get("claim_page_o")), clean(row.get("n_o")),
            clean(row.get("es_value_o")), clean(row.get("es_type_o")), clean(row.get("pval_value_o")),
            clean(row.get("prereg_o")), clean(row.get("n_r")), clean(row.get("es_value_r")),
            clean(row.get("es_type_r")), clean(row.get("pval_value_r")), clean(row.get("prereg_r")),
            clean(row.get("author_overlap")), clean(row.get("author_overlap_pct")),
            clean(row.get("reported_success")), clean(row.get("reported_success_quote")),
            clean(row.get("reported_success_quote_source")), "fred",
        )
        conn.execute(
            """INSERT INTO effect_records(
                 effect_uid,entry_id,effect_id,fred_id,original_work_id,report_work_id,
                 original_doi,report_doi,original_reference,report_reference,report_url,
                 original_study,report_study,discipline,tags,description,original_claim_text,
                 original_claim_page,original_n,original_effect_value,original_effect_type,
                 original_p_value,original_preregistration,report_n,report_effect_value,
                 report_effect_type,report_p_value,report_preregistration,author_overlap,
                 author_overlap_pct,reported_success,reported_success_quote,
                 reported_success_quote_source,source_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            values,
        )
        assertion(conn, "fred", "effect", effect_uid, "published_row", row, timestamp)
    return dois


def import_observatory(conn, rows: list[dict[str, str]], timestamp: str,
                       limit: int, snapshot_version: str) -> set[str]:
    """Import the CC BY 4.0 Observatory snapshot as version-scoped assertions.

    Row numbers are stable only inside a named snapshot. `upstream_effect_id`
    remains separate because it is not populated for every record and because
    the snapshot legitimately contains many rows per DOI pair.
    """
    selected = rows if limit <= 0 else rows[:limit]
    dois: set[str] = set()
    for row_number, row in enumerate(selected, start=2):
        doi_o = normalize_doi(row.get("original_url"))
        doi_r = normalize_doi(row.get("replication_url"))
        owid = insert_work(conn, doi_o, clean(row.get("original_title")),
                           as_year(row.get("original_year")), clean(row.get("original_journal")), None)
        rwid = insert_work(conn, doi_r, clean(row.get("replication_title")),
                           as_year(row.get("replication_year")), clean(row.get("replication_journal")), None)
        if doi_o:
            dois.add(doi_o)
        if doi_r:
            dois.add(doi_r)
        record_id = f"observatory:{snapshot_version}:{row_number}"
        conn.execute(
            """INSERT INTO observatory_records(
                 record_id,snapshot_version,source_row_number,upstream_effect_id,
                 original_work_id,report_work_id,original_doi,report_doi,description,
                 result,replication_type,original_n,original_effect_value,original_effect_type,
                 original_effect_r,original_p_value,report_n,report_effect_value,
                 report_effect_type,report_effect_r,report_p_value,field,discipline,
                 subdiscipline,tags,initiative_tag,validation_status,validated_person,
                 source_label,explanation,confidence,ai_version,source_id)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (record_id, snapshot_version, row_number, clean(row.get("upstream_effect_id")),
             owid, rwid, doi_o, doi_r, clean(row.get("description")), clean(row.get("result")),
             clean(row.get("replication_type")), clean(row.get("original_n")),
             clean(row.get("original_es")), clean(row.get("original_es_type")),
             clean(row.get("original_es_r")), clean(row.get("original_p_value")),
             clean(row.get("replication_n")), clean(row.get("replication_es")),
             clean(row.get("replication_es_type")), clean(row.get("replication_es_r")),
             clean(row.get("replication_p_value")), clean(row.get("field")),
             clean(row.get("discipline")), clean(row.get("subdiscipline")), clean(row.get("tags")),
             clean(row.get("replication_initiative_tag")), clean(row.get("validated")),
             clean(row.get("validated_person")), clean(row.get("source")),
             clean(row.get("explanation")), clean(row.get("confidence")),
             clean(row.get("ai_version")), "observatory"),
        )
        assertion(conn, "observatory", "observatory_record", record_id,
                  "published_row", row, timestamp)
    return dois


def openalex_batches(dois: list[str], api_key: str | None, batch_size: int = 40):
    for start in range(0, len(dois), batch_size):
        batch = dois[start:start + batch_size]
        params = {"filter": "doi:" + "|".join(f"https://doi.org/{doi}" for doi in batch), "per-page": 100}
        if api_key:
            params["api_key"] = api_key
        url = OPENALEX_URL + "?" + urllib.parse.urlencode(params)
        data = json.loads(fetch_bytes(url).decode("utf-8"))
        yield from data.get("results", [])
        if start + batch_size < len(dois):
            time.sleep(0.15)


def import_openalex(conn, record: dict[str, Any], timestamp: str) -> bool:
    doi = normalize_doi((record.get("ids") or {}).get("doi") or record.get("doi"))
    if not doi:
        return False
    existing = conn.execute("SELECT work_id FROM works WHERE doi = ?", (doi,)).fetchone()
    if not existing:
        # OpenAlex can return a canonical DOI that differs from the queried
        # legacy/encoded DOI. Do not create an unlinked work or silently decide
        # that the identifiers are aliases; alias resolution belongs in the
        # explicit reviewable crosswalk layer.
        return False
    wid = existing[0]
    primary_location = record.get("primary_location") or {}
    source = primary_location.get("source") or {}
    best_oa = record.get("best_oa_location") or {}
    conn.execute(
        """INSERT INTO works(work_id,doi,openalex_id,title,publication_year,venue,work_type,
                             cited_by_count,is_open_access,oa_url,metadata_status)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(doi) DO UPDATE SET
             openalex_id=excluded.openalex_id,title=COALESCE(excluded.title,works.title),
             publication_year=COALESCE(excluded.publication_year,works.publication_year),
             venue=COALESCE(excluded.venue,works.venue),work_type=excluded.work_type,
             cited_by_count=excluded.cited_by_count,is_open_access=excluded.is_open_access,
             oa_url=COALESCE(excluded.oa_url,works.oa_url),metadata_status='openalex-resolved'""",
        (wid, doi, short_openalex_id(record.get("id")), clean(record.get("title")),
         record.get("publication_year"), clean(source.get("display_name")), clean(record.get("type")),
         record.get("cited_by_count"), int(bool((record.get("open_access") or {}).get("is_oa"))),
         clean(best_oa.get("landing_page_url") or best_oa.get("pdf_url")), "openalex-resolved"),
    )
    assertion(conn, "openalex", "work", wid, "metadata", {
        "openalex_id": record.get("id"), "title": record.get("title"),
        "publication_year": record.get("publication_year"),
        "cited_by_count": record.get("cited_by_count"),
    }, timestamp, record)

    for position, authorship in enumerate(record.get("authorships") or [], start=1):
        author = authorship.get("author") or {}
        aid = short_openalex_id(author.get("id")) or local_entity_id("person", author.get("display_name") or "unknown", doi)
        method = "openalex-id" if author.get("id") else "work-scoped-name"
        confidence = 1.0 if author.get("id") else 0.35
        conn.execute(
            """INSERT INTO persons(person_id,openalex_id,orcid,display_name,resolution_method,resolution_confidence)
               VALUES(?,?,?,?,?,?) ON CONFLICT(person_id) DO UPDATE SET
                 orcid=COALESCE(excluded.orcid,persons.orcid),display_name=excluded.display_name""",
            (aid, short_openalex_id(author.get("id")), clean(author.get("orcid")),
             clean(author.get("display_name")) or "Unknown author", method, confidence),
        )
        raw_affiliations = authorship.get("raw_affiliation_strings") or []
        conn.execute(
            """INSERT OR REPLACE INTO authorships
               (work_id,person_id,author_position,is_corresponding,raw_affiliation_strings)
               VALUES(?,?,?,?,?)""",
            (wid, aid, position, int(bool(authorship.get("is_corresponding"))), json_text(raw_affiliations)),
        )
        for institution in authorship.get("institutions") or []:
            oid = short_openalex_id(institution.get("id")) or local_entity_id("organization", institution.get("display_name") or "unknown")
            method_o = "openalex-id" if institution.get("id") else "name-only"
            confidence_o = 1.0 if institution.get("id") else 0.45
            conn.execute(
                """INSERT INTO organizations(organization_id,openalex_id,ror,display_name,country_code,
                                             organization_type,resolution_method,resolution_confidence)
                   VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(organization_id) DO UPDATE SET
                     ror=COALESCE(excluded.ror,organizations.ror),display_name=excluded.display_name,
                     country_code=COALESCE(excluded.country_code,organizations.country_code)""",
                (oid, short_openalex_id(institution.get("id")), clean(institution.get("ror")),
                 clean(institution.get("display_name")) or "Unknown organization",
                 clean(institution.get("country_code")), clean(institution.get("type")), method_o, confidence_o),
            )
            conn.execute(
                """INSERT OR REPLACE INTO affiliations
                   (work_id,person_id,organization_id,provenance_source_id,confidence)
                   VALUES(?,?,?,?,?)""", (wid, aid, oid, "openalex", confidence_o),
            )
    return True


def source_sha256(source: str, cache: Path) -> str:
    path = Path(source) if not source.startswith(("http://", "https://")) else cache
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(conn, source_id: str, version: str, sha: str | None, rows: int, timestamp: str) -> None:
    conn.execute("INSERT OR REPLACE INTO source_snapshots(source_id,version,sha256,row_count,retrieved_at) "
                 "VALUES(?,?,?,?,?)", (source_id, version, sha, rows, timestamp))


def validate_sources(conn, run_id: str, timestamp: str, flora_rows, fred_rows, observatory_rows,
                     observatory_version: str) -> dict[str, dict[str, int]]:
    """Run the source-neutral rule set on every imported raw row."""
    summary: dict[str, dict[str, int]] = {}
    batches = (
        ("flora", "flora_relationship", ((clean(r.get("id")), r) for r in flora_rows)),
        ("fred", "fred_effect", ((clean(r.get("effect_uid")), r) for r in fred_rows)),
        ("observatory", "observatory_record",
         ((f"observatory:{observatory_version}:{n}", r) for n, r in enumerate(observatory_rows, start=2))),
    )
    for source_id, entity_type, items in batches:
        counts = {"reject": 0, "flag": 0, "info": 0}
        for index, (entity_id, row) in enumerate(items):
            entity_id = entity_id or f"{source_id}:row-{index + 2}"
            for finding in record_findings(conn, run_id, source_id, entity_type, entity_id,
                                           validate_record(source_id, row), timestamp):
                counts[finding.severity] += 1
        summary[source_id] = counts
    return summary


def write_reports(directory: Path, crosswalk: dict[str, Any]) -> list[str]:
    directory.mkdir(parents=True, exist_ok=True)
    columns = ["source_row_number", "record_id", "upstream_effect_id", "legacy_effect_id", "effect_uid",
               "fred_release", "status", "reason", "method", "confidence", "original_doi_agrees",
               "report_doi_agrees", "observatory_original_doi", "fred_original_doi",
               "observatory_report_doi", "fred_report_doi", "hints", "link_id"]
    upstream_csv = directory / "fred_upstream_crosswalk.csv"
    with upstream_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in crosswalk["upstream_rows"]:
            writer.writerow({**row, "hints": json_text(row.get("hints"))})
    summary_json = directory / "crosswalk_summary.json"
    summary_json.write_text(json.dumps({k: v for k, v in crosswalk.items() if k != "upstream_rows"},
                                       indent=2), encoding="utf-8")
    return [str(upstream_csv), str(summary_json)]


def build(args: argparse.Namespace) -> dict[str, Any]:
    timestamp = now()
    run_id = f"run-{timestamp.replace(':', '').replace('-', '')[:15]}"
    rows = load_csv(args.flora, args.cache, args.refresh)
    fred_rows = load_csv(args.fred, args.fred_cache, args.refresh)
    observatory_rows = load_csv(args.observatory, args.observatory_cache, args.refresh)
    shas = {"flora": source_sha256(args.flora, args.cache),
            "fred": source_sha256(args.fred, args.fred_cache),
            "observatory": source_sha256(args.observatory, args.observatory_cache)}
    flora_version = f"flora-main@sha256:{shas['flora'][:12]}"
    args.database.parent.mkdir(parents=True, exist_ok=True)
    if args.database.exists():
        args.database.unlink()
    with closing(init_db(args.database)) as conn:
        conn.execute("INSERT INTO pipeline_runs(run_id,started_at,parameters) VALUES(?,?,?)",
                     (run_id, timestamp, json_text({k: str(v) for k, v in vars(args).items()})))
        upsert_source(conn, "flora", "FLoRA", args.flora, "CC BY 4.0", timestamp)
        upsert_source(conn, "fred", f"FReD {FRED_RELEASE}", args.fred, "CC BY 4.0", timestamp)
        upsert_source(conn, "observatory", f"Metascience Observatory {args.observatory_version}",
                      args.observatory, "CC BY 4.0", timestamp)
        upsert_source(conn, "openalex", "OpenAlex", "https://openalex.org", "CC0 data", timestamp)
        flora_sel = rows if args.limit <= 0 else rows[:args.limit]
        fred_sel = fred_rows if args.fred_limit <= 0 else fred_rows[:args.fred_limit]
        obs_sel = observatory_rows if args.observatory_limit <= 0 else observatory_rows[:args.observatory_limit]
        snapshot(conn, "flora", flora_version, shas["flora"], len(flora_sel), timestamp)
        snapshot(conn, "fred", FRED_RELEASE, shas["fred"], len(fred_sel), timestamp)
        snapshot(conn, "observatory", args.observatory_version, shas["observatory"], len(obs_sel), timestamp)
        dois = import_flora(conn, rows, timestamp, args.limit)
        dois.update(import_fred(conn, fred_rows, timestamp, args.fred_limit))
        dois.update(import_observatory(conn, observatory_rows, timestamp,
                                       args.observatory_limit, args.observatory_version))
        validation = validate_sources(conn, run_id, timestamp, flora_sel, fred_sel, obs_sel,
                                      args.observatory_version)
        crosswalk = build_crosswalk(conn, run_id, timestamp, flora_version, args.observatory_version)
        review = apply_review_ledger(conn, args.review_ledger, run_id)
        reports = write_reports(args.reports, crosswalk)
        resolved = 0
        if not args.skip_openalex and dois:
            enrich_dois = sorted(dois)
            if args.openalex_limit > 0:
                enrich_dois = enrich_dois[:args.openalex_limit]
            for record in openalex_batches(enrich_dois, os.environ.get("OPENALEX_API_KEY")):
                if import_openalex(conn, record, timestamp):
                    resolved += 1
        conn.commit()
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("works", "relationships", "effect_records", "observatory_records",
                          "persons", "organizations", "authorships", "affiliations", "source_assertions",
                          "crosswalk_links", "validation_events", "quarantine_records", "decision_history")
        }
    return {"database": str(args.database), "run_id": run_id, "validation": validation,
            "crosswalk": {k: v for k, v in crosswalk.items() if k != "upstream_rows"},
            "review_ledger": review, "reports": reports,
            "flora_rows_available": len(rows),
            "flora_rows_imported": len(rows) if args.limit <= 0 else min(args.limit, len(rows)),
            "fred_rows_available": len(fred_rows),
            "fred_rows_imported": len(fred_rows) if args.fred_limit <= 0 else min(args.fred_limit, len(fred_rows)),
            "observatory_rows_available": len(observatory_rows),
            "observatory_rows_imported": len(observatory_rows) if args.observatory_limit <= 0 else min(args.observatory_limit, len(observatory_rows)),
            "openalex_works_resolved": resolved, **counts}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flora", default=FLORA_URL, help="FLoRA CSV path or URL")
    parser.add_argument("--cache", type=Path, default=Path("data/raw/flora.csv"))
    parser.add_argument("--fred", default=FRED_URL, help="FReD CSV path or URL")
    parser.add_argument("--fred-cache", type=Path, default=Path("data/raw/fred.csv"))
    parser.add_argument("--observatory", default=OBSERVATORY_URL, help="Observatory CSV path or URL")
    parser.add_argument("--observatory-cache", type=Path, default=Path("data/raw/observatory.csv"))
    parser.add_argument("--observatory-version", default=OBSERVATORY_VERSION)
    parser.add_argument("--database", type=Path, default=Path("data/lighthouse_mvp.sqlite"))
    parser.add_argument("--limit", type=int, default=0, help="FLoRA relationship rows (0 = all)")
    parser.add_argument("--reports", type=Path, default=Path("data/reports"),
                        help="Directory for generated crosswalk reports (git-ignored)")
    parser.add_argument("--review-ledger", type=Path, default=Path("data/review/decisions.jsonl"),
                        help="Local JSONL of reviewer decisions replayed after each rebuild")
    parser.add_argument("--fred-limit", type=int, default=0, help="FReD effect rows (0 = all)")
    parser.add_argument("--observatory-limit", type=int, default=0, help="Observatory rows (0 = all)")
    parser.add_argument("--openalex-limit", type=int, default=100, help="DOIs to enrich (0 = all)")
    parser.add_argument("--refresh", action="store_true", help="Refresh the cached FLoRA CSV")
    parser.add_argument("--skip-openalex", action="store_true")
    return parser.parse_args()


def main() -> None:
    print(json.dumps(build(parse_args()), indent=2))


if __name__ == "__main__":
    main()
