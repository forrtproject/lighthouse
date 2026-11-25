"""Source-neutral validation, quarantine, and decision history for Lighthouse.

Adapted concepts from the Metascience Observatory ``data_ingestor``
(``validation_rules.py`` severities and the append-only quarantine log in
``data_ingestor.py``), generalised so that FLoRA, FReD, Observatory, and future
adapters share one contract:

* A *finding* is ``reject`` (record cannot be counted until reviewed), ``flag``
  (suspicious, counted, surfaced), or ``info`` (expected oddity, recorded).
* Every finding is persisted as an append-only ``validation_events`` row.
* A ``reject`` opens a ``quarantine_records`` row. Quarantined records stay in
  the raw tables and remain visible, but are excluded from unique counts.
* Every status change of a crosswalk link or quarantine record is written to the
  append-only ``decision_history`` first; SQLite triggers refuse any status
  that does not equal the latest decision, and refuse edits/deletes of history.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from lighthouse_data import normalize_doi

SEVERITIES = ("reject", "flag", "info")
MIN_YEAR = 1600


@dataclass(frozen=True)
class Finding:
    rule_id: str
    field: str
    value: str | None
    severity: str
    message: str

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"unknown severity {self.severity!r}")


# Adapter field maps: each source is projected onto the same neutral record so
# one rule set covers every source. Missing keys simply skip the rule.
FIELD_MAPS: dict[str, dict[str, str]] = {
    "flora": {"permanent_id": "id", "original_doi": "doi_o", "report_doi": "doi_r",
              "original_year": "year_o", "report_year": "year_r"},
    "fred": {"permanent_id": "effect_uid", "original_doi": "doi_o", "report_doi": "doi_r",
             "original_year": "year_o", "report_year": "year_r",
             "original_n": "n_o", "report_n": "n_r",
             "original_p": "pval_value_o", "report_p": "pval_value_r"},
    "observatory": {"original_doi": "original_url", "report_doi": "replication_url",
                    "original_year": "original_year", "report_year": "replication_year",
                    "original_n": "original_n", "report_n": "replication_n",
                    "original_p": "original_p_value", "report_p": "replication_p_value",
                    "validated": "validated"},
}


def _s(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.upper() in {"NA", "NAN", "NULL"} else text


def _float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def validate_record(source_id: str, row: Mapping[str, Any], current_year: int | None = None) -> list[Finding]:
    """Run the source-neutral rule set on one raw source row."""
    fmap = FIELD_MAPS.get(source_id, {})
    get = lambda key: _s(row.get(fmap[key])) if key in fmap else None  # noqa: E731
    year_cap = current_year or datetime.now(timezone.utc).year
    out: list[Finding] = []

    if "permanent_id" in fmap and not get("permanent_id"):
        out.append(Finding("permanent_id_missing", fmap["permanent_id"], None, "reject",
                           "record has no permanent identifier and cannot be referenced stably"))

    dois = {}
    for side in ("original", "report"):
        key = f"{side}_doi"
        if key not in fmap:
            continue
        raw = get(key)
        if not raw:
            out.append(Finding("doi_missing", fmap[key], None, "info",
                               f"no {side} DOI; this side cannot be crosswalked"))
            continue
        if len(re.findall(r"doi\.org/", raw, re.I)) > 1:
            out.append(Finding("doi_doubled_prefix", fmap[key], raw, "flag",
                               "doubled DOI resolver prefix"))
        doi = normalize_doi(raw)
        if not doi:
            out.append(Finding("doi_unparseable", fmap[key], raw, "flag",
                               f"{side} identifier is present but is not a DOI"))
        dois[side] = doi
    if dois.get("original") and dois.get("original") == dois.get("report"):
        out.append(Finding("doi_self_pair", fmap["report_doi"], dois["report"], "reject",
                           "original and report resolve to the same DOI"))

    years = {}
    for side in ("original", "report"):
        key = f"{side}_year"
        raw = get(key) if key in fmap else None
        if not raw:
            continue
        year = _float(raw)
        if year is None:
            out.append(Finding("year_nonnumeric", fmap[key], raw, "flag", "non-numeric year"))
        elif not MIN_YEAR <= year <= year_cap:
            out.append(Finding("year_out_of_range", fmap[key], raw, "flag",
                               f"year outside {MIN_YEAR}-{year_cap}"))
        else:
            years[side] = year
    if "original" in years and "report" in years and years["report"] < years["original"]:
        out.append(Finding("report_predates_original", fmap["report_year"], str(int(years["report"])),
                           "flag", "report year precedes original; check preprint/journal dates"))

    for side in ("original", "report"):
        key = f"{side}_n"
        raw = get(key) if key in fmap else None
        if raw:
            n = _float(raw)
            if n is None:
                out.append(Finding("n_nonnumeric", fmap[key], raw, "flag", "sample size is not a number"))
            elif n <= 0:
                out.append(Finding("n_nonpositive", fmap[key], raw, "reject", "sample size must be positive"))
        key = f"{side}_p"
        raw = get(key) if key in fmap else None
        if raw:
            p = _float(raw)
            if p is None:
                out.append(Finding("p_nonnumeric", fmap[key], raw, "flag", "non-numeric p-value"))
            elif not 0 <= p <= 1:
                out.append(Finding("p_out_of_range", fmap[key], raw, "reject", "a p-value must lie in [0, 1]"))
            elif p == 0:
                out.append(Finding("p_exactly_zero", fmap[key], raw, "flag",
                                   "p = 0 is a rounding artifact for continuous statistics"))

    validated = get("validated") if "validated" in fmap else None
    if validated and validated.lower() not in {"yes", "no"}:
        out.append(Finding("vocabulary_variant", fmap["validated"], validated, "info",
                           "source vocabulary variant (expected yes|no); kept verbatim"))
    return out


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_id(prefix: str, *parts: Any) -> str:
    material = "|".join("" if p is None else str(p) for p in parts)
    return f"{prefix}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:16]}"


def record_findings(conn, run_id: str, source_id: str, entity_type: str, entity_id: str,
                    findings: Iterable[Finding], timestamp: str | None = None) -> list[Finding]:
    """Persist findings; open a quarantine record when any finding rejects."""
    findings = list(findings)
    ts = timestamp or now()
    conn.executemany(
        """INSERT INTO validation_events(run_id,source_id,entity_type,entity_id,rule_id,
               field_name,observed_value,severity,message,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        [(run_id, source_id, entity_type, entity_id, f.rule_id, f.field, f.value,
          f.severity, f.message, ts) for f in findings],
    )
    rejects = [f for f in findings if f.severity == "reject"]
    if rejects:
        open_quarantine(conn, run_id, entity_type, entity_id, source_id,
                        reason="validation_reject",
                        rule_ids=sorted({f.rule_id for f in rejects}),
                        evidence=[f.__dict__ for f in rejects], timestamp=ts)
    return findings


def open_quarantine(conn, run_id: str, subject_type: str, subject_id: str, source_id: str,
                    reason: str, rule_ids: list[str], evidence: Any = None,
                    timestamp: str | None = None) -> str:
    ts = timestamp or now()
    qid = stable_id("q", subject_type, subject_id, reason)
    exists = conn.execute("SELECT 1 FROM quarantine_records WHERE quarantine_id=?", (qid,)).fetchone()
    if exists:
        return qid
    conn.execute(
        """INSERT INTO quarantine_records(quarantine_id,subject_type,subject_id,source_id,reason,
               rule_ids,evidence,status,run_id,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (qid, subject_type, subject_id, source_id, reason, json.dumps(rule_ids),
         json.dumps(evidence, ensure_ascii=False, sort_keys=True, default=str),
         "quarantined", run_id, ts),
    )
    conn.execute(
        """INSERT INTO decision_history(subject_type,subject_id,action,status_before,status_after,
               actor,rationale,evidence,run_id,created_at)
           VALUES('quarantine_record',?,?,NULL,'quarantined',?,?,?,?,?)""",
        (qid, "auto_quarantine", "lighthouse-validation", reason,
         json.dumps(rule_ids), run_id, ts),
    )
    return qid


LINK_STATUSES = ("accepted", "quarantined", "rejected")
QUARANTINE_STATUSES = ("quarantined", "released", "rejected")


def record_decision(conn, subject_type: str, subject_id: str, status_after: str, *,
                    action: str, actor: str, rationale: str, evidence: Any = None,
                    run_id: str | None = None, timestamp: str | None = None) -> int:
    """Append a decision, then move the subject's materialised status.

    History is written first; the status-guard triggers refuse any status that
    differs from the latest decision, so the two cannot drift apart.
    """
    if not rationale or not rationale.strip():
        raise ValueError("every decision needs a rationale")
    table, key, allowed = {
        "crosswalk_link": ("crosswalk_links", "link_id", LINK_STATUSES),
        "quarantine_record": ("quarantine_records", "quarantine_id", QUARANTINE_STATUSES),
    }[subject_type]
    if status_after not in allowed:
        raise ValueError(f"{status_after!r} is not a valid {subject_type} status")
    row = conn.execute(f"SELECT status FROM {table} WHERE {key}=?", (subject_id,)).fetchone()
    if row is None:
        raise KeyError(f"{subject_type} {subject_id} not found")
    cur = conn.execute(
        """INSERT INTO decision_history(subject_type,subject_id,action,status_before,status_after,
               actor,rationale,evidence,run_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (subject_type, subject_id, action, row[0], status_after, actor, rationale,
         json.dumps(evidence, ensure_ascii=False, sort_keys=True, default=str) if evidence is not None else None,
         run_id, timestamp or now()),
    )
    conn.execute(f"UPDATE {table} SET status=? WHERE {key}=?", (status_after, subject_id))
    return cur.lastrowid


def review_link(conn, link_id: str, accept: bool, actor: str, rationale: str,
                run_id: str | None = None) -> None:
    """Human review of a quarantined link; also closes its queue record."""
    record_decision(conn, "crosswalk_link", link_id, "accepted" if accept else "rejected",
                    action="reviewer_accept" if accept else "reviewer_reject",
                    actor=actor, rationale=rationale, run_id=run_id)
    for (qid,) in conn.execute(
            "SELECT quarantine_id FROM quarantine_records WHERE subject_type='crosswalk_link' "
            "AND subject_id=? AND status='quarantined'", (link_id,)).fetchall():
        record_decision(conn, "quarantine_record", qid, "released" if accept else "rejected",
                        action="reviewer_close", actor=actor, rationale=rationale, run_id=run_id)


def apply_review_ledger(conn, path: Path, run_id: str) -> dict[str, int]:
    """Replay local reviewer decisions (JSONL) after a rebuild.

    Link IDs are deterministic hashes of endpoints and method, so decisions
    survive rebuilds while the inputs are unchanged. Decisions on subjects that
    no longer exist are logged as validation events instead of silently lost.
    """
    stats = {"applied": 0, "orphaned": 0, "invalid": 0}
    if not path.exists():
        return stats
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        entry = json.loads(line)
        link_id = entry.get("link_id", "")
        decision = entry.get("decision")
        actor = str(entry.get("actor") or "").strip()
        rationale = str(entry.get("rationale") or "").strip()
        if decision not in {"accept", "reject"} or not actor or not rationale:
            record_findings(
                conn, run_id, "lighthouse-review", "review_decision", f"{path.name}:{line_no}",
                [Finding(
                    "invalid_review_decision", "decision", str(decision), "flag",
                    "review decision must be accept or reject and include a non-empty actor and rationale",
                )],
            )
            stats["invalid"] += 1
            continue
        exists = conn.execute("SELECT 1 FROM crosswalk_links WHERE link_id=?", (link_id,)).fetchone()
        if not exists:
            record_findings(conn, run_id, "lighthouse-review", "review_decision", f"{path.name}:{line_no}",
                            [Finding("orphaned_review_decision", "link_id", link_id, "flag",
                                     "reviewer decision refers to a link absent from this build")])
            stats["orphaned"] += 1
            continue
        review_link(conn, link_id, decision == "accept", actor, rationale, run_id)
        stats["applied"] += 1
    return stats
