"""Explicit FLoRA ↔ FReD ↔ Observatory crosswalk.

Three link families, all many-to-many and all versioned:

1. ``same_effect`` via upstream ID (Observatory ``fred:N`` → FReD effect).
   ``fred:N`` is FReD's *release-specific legacy* ``effect_id``, not the
   permanent ``effect_uid``. A link is auto-accepted only when ``N`` resolves to
   exactly one effect in the pinned FReD release AND the normalised original and
   report DOIs of both records agree. Everything else is quarantined.

2. ``same_effect`` candidates without a usable upstream ID. Candidates share the
   DOI pair and are ranked by effect/study features, but are always
   quarantined: a DOI pair (plus heuristics) is not independent justification,
   and many-lab / multi-effect papers legitimately share one DOI pair.

3. ``part_of`` containment of an effect-level record in a FLoRA relationship.
   A FLoRA relationship *is* an original→report paper pair, so containment is
   defined by the pair; it is accepted only when exactly one FLoRA relationship
   carries that pair, and quarantined otherwise. Containment never merges
   effect-level records with one another.

No link ever deletes, merges, or rewrites a source record.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from lighthouse_validation import Finding, open_quarantine, record_decision, record_findings, stable_id

FRED_RELEASE = "2026.11.2"
ACTOR = "lighthouse-crosswalk/1"
MAX_CANDIDATES_PER_RECORD = 5

UPSTREAM_ACCEPT_CONFIDENCE = 0.99
PART_OF_UNIQUE_CONFIDENCE = 0.95
CANDIDATE_MAX_CONFIDENCE = 0.6


def _tokens(text: str | None) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 2}


def _num(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _same_number(a: Any, b: Any, tolerance: float = 0.005) -> bool | None:
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return None
    return abs(x - y) <= max(tolerance, tolerance * abs(x))


def feature_agreement(obs: dict[str, Any], effect: dict[str, Any]) -> dict[str, Any]:
    """Effect/study-level features used to rank candidates (never to accept)."""
    a, b = _tokens(obs.get("description")), _tokens(effect.get("description"))
    jaccard = round(len(a & b) / len(a | b), 3) if a and b else None
    checks = {
        "description_jaccard": jaccard,
        "original_n_equal": _same_number(obs.get("original_n"), effect.get("original_n")),
        "report_n_equal": _same_number(obs.get("report_n"), effect.get("report_n")),
        "original_es_equal": _same_number(obs.get("original_effect_value"), effect.get("original_effect_value")),
        "report_es_equal": _same_number(obs.get("report_effect_value"), effect.get("report_effect_value")),
    }
    parts = [jaccard] if jaccard is not None else []
    parts += [1.0 if v else 0.0 for k, v in checks.items() if k != "description_jaccard" and v is not None]
    checks["score"] = round(sum(parts) / len(parts), 3) if parts else 0.0
    checks["features_compared"] = len(parts)
    return checks


def doi_hint(obs_doi: str | None, fred_doi: str | None) -> str | None:
    """Explain a disagreement without resolving it."""
    if not obs_doi or not fred_doi:
        return "doi_side_missing"
    if fred_doi.replace("/2f", "/", 1) == obs_doi or obs_doi.replace("/2f", "/", 1) == fred_doi:
        return "probable_url_encoding_artifact"
    if re.sub(r"/{2,}", "/", fred_doi) == re.sub(r"/{2,}", "/", obs_doi):
        return "doubled_slash_variant"
    return None


class CrosswalkBuilder:
    def __init__(self, conn, run_id: str, timestamp: str, flora_version: str | None,
                 observatory_snapshot: str | None, fred_release: str = FRED_RELEASE):
        self.conn = conn
        self.run_id = run_id
        self.ts = timestamp
        self.versions = (flora_version, fred_release, observatory_snapshot)
        self.fred_release = fred_release

    def add_link(self, left: tuple[str, str], right: tuple[str, str], kind: str, method: str,
                 confidence: float, status: str, reason: str, evidence: dict[str, Any]) -> str:
        link_id = stable_id("xw", *left, *right, kind, method, *self.versions)
        if self.conn.execute("SELECT 1 FROM crosswalk_links WHERE link_id=?", (link_id,)).fetchone():
            return link_id
        # Insert as 'quarantined' (the conservative default), then move status
        # through the decision log so the status guard holds from the first row.
        self.conn.execute(
            """INSERT INTO crosswalk_links(link_id,left_type,left_id,right_type,right_id,link_kind,
                   method,confidence,status,reason,evidence,flora_version,fred_release,
                   observatory_snapshot,run_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,'quarantined',?,?,?,?,?,?,?)""",
            (link_id, *left, *right, kind, method, round(confidence, 3), reason,
             json.dumps(evidence, ensure_ascii=False, sort_keys=True, default=str),
             *self.versions, self.run_id, self.ts),
        )
        quarantined = status == "quarantined"
        self.conn.execute(
            """INSERT INTO decision_history(subject_type,subject_id,action,status_before,status_after,
                   actor,rationale,evidence,run_id,created_at)
               VALUES('crosswalk_link',?,?,NULL,'quarantined',?,?,NULL,?,?)""",
            (link_id, "auto_quarantine" if quarantined else "created", ACTOR,
             reason if quarantined else "link created in conservative state", self.run_id, self.ts),
        )
        if not quarantined:
            action = {"accepted": "auto_accept", "rejected": "auto_reject"}[status]
            record_decision(self.conn, "crosswalk_link", link_id, status, action=action, actor=ACTOR,
                            rationale=reason, run_id=self.run_id, timestamp=self.ts)
        else:
            open_quarantine(self.conn, self.run_id, "crosswalk_link", link_id, "lighthouse-crosswalk",
                            reason=reason, rule_ids=[method], evidence={"left": left, "right": right},
                            timestamp=self.ts)
        return link_id

    # -- loaders -----------------------------------------------------------
    def _effects(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            """SELECT effect_uid, effect_id, original_doi, report_doi, description, original_n,
                      report_n, original_effect_value, report_effect_value FROM effect_records""")]

    def _observatory(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            """SELECT record_id, source_row_number, snapshot_version, upstream_effect_id, original_doi,
                      report_doi, description, original_n, report_n, original_effect_value,
                      report_effect_value FROM observatory_records ORDER BY source_row_number""")]

    # -- link families -----------------------------------------------------
    def upstream_links(self) -> list[dict[str, Any]]:
        """Validate every ``fred:N`` upstream ID; return one result row per record."""
        by_legacy: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for effect in self._effects():
            if effect["effect_id"]:
                by_legacy[str(effect["effect_id"]).strip()].append(effect)
        results = []
        for obs in self._observatory():
            upstream = (obs["upstream_effect_id"] or "").strip()
            if not upstream:
                continue
            namespace, _, legacy = upstream.partition(":")
            base = {"record_id": obs["record_id"], "source_row_number": obs["source_row_number"],
                    "upstream_effect_id": upstream, "fred_release": self.fred_release,
                    "observatory_original_doi": obs["original_doi"],
                    "observatory_report_doi": obs["report_doi"]}
            if namespace != "fred" or not legacy.strip().isdigit():
                record_findings(self.conn, self.run_id, "observatory", "observatory_record", obs["record_id"],
                                [Finding("upstream_id_unrecognised", "upstream_effect_id", upstream, "flag",
                                         "upstream ID is not in the fred:N namespace")], self.ts)
                results.append({**base, "status": "quarantined", "reason": "upstream_id_unrecognised"})
                continue
            matches = by_legacy.get(legacy.strip(), [])
            if len(matches) != 1:
                reason = "upstream_id_not_in_release" if not matches else "upstream_id_ambiguous_in_release"
                record_findings(self.conn, self.run_id, "observatory", "observatory_record", obs["record_id"],
                                [Finding(reason, "upstream_effect_id", upstream, "flag",
                                         f"legacy effect_id {legacy} resolves to {len(matches)} effects "
                                         f"in FReD {self.fred_release}")], self.ts)
                open_quarantine(self.conn, self.run_id, "observatory_record", obs["record_id"], "observatory",
                                reason=reason, rule_ids=[reason],
                                evidence={"upstream_effect_id": upstream,
                                          "candidates": [m["effect_uid"] for m in matches]},
                                timestamp=self.ts)
                for effect in matches:
                    self.add_link(("observatory_record", obs["record_id"]), ("fred_effect", effect["effect_uid"]),
                                  "same_effect", "upstream_effect_id+doi_pair", 0.3, "quarantined", reason,
                                  {**base, "effect_uid": effect["effect_uid"]})
                results.append({**base, "status": "quarantined", "reason": reason,
                                "candidate_effect_uids": [m["effect_uid"] for m in matches]})
                continue
            effect = matches[0]
            o_ok = bool(obs["original_doi"]) and obs["original_doi"] == effect["original_doi"]
            r_ok = bool(obs["report_doi"]) and obs["report_doi"] == effect["report_doi"]
            evidence = {**base, "legacy_effect_id": legacy, "effect_uid": effect["effect_uid"],
                        "fred_original_doi": effect["original_doi"], "fred_report_doi": effect["report_doi"],
                        "original_doi_agrees": o_ok, "report_doi_agrees": r_ok,
                        "features": feature_agreement(obs, effect)}
            if o_ok and r_ok:
                status, reason, confidence = "accepted", "upstream_id_unique_and_both_dois_agree", UPSTREAM_ACCEPT_CONFIDENCE
            else:
                sides = [s for s, ok in (("original", o_ok), ("report", r_ok)) if not ok]
                reason = "doi_disagreement_" + "_and_".join(sides)
                status, confidence = "quarantined", (0.05 if len(sides) == 2 else 0.4)
                evidence["hints"] = {
                    "original": None if o_ok else doi_hint(obs["original_doi"], effect["original_doi"]),
                    "report": None if r_ok else doi_hint(obs["report_doi"], effect["report_doi"]),
                }
            link_id = self.add_link(("observatory_record", obs["record_id"]), ("fred_effect", effect["effect_uid"]),
                                    "same_effect", "upstream_effect_id+doi_pair", confidence, status, reason, evidence)
            results.append({**evidence, "link_id": link_id, "status": status, "reason": reason,
                            "method": "upstream_effect_id+doi_pair", "confidence": confidence})
        return results

    def candidate_links(self) -> dict[str, int]:
        """Rank DOI-pair candidates for records lacking an accepted upstream link."""
        effects_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for effect in self._effects():
            if effect["original_doi"] and effect["report_doi"]:
                effects_by_pair[(effect["original_doi"], effect["report_doi"])].append(effect)
        accepted = {row[0] for row in self.conn.execute(
            "SELECT left_id FROM crosswalk_links WHERE link_kind='same_effect' AND status='accepted' "
            "AND left_type='observatory_record'")}
        stats = {"records_considered": 0, "records_with_candidates": 0, "candidate_links": 0}
        for obs in self._observatory():
            if obs["record_id"] in accepted:
                continue
            stats["records_considered"] += 1
            pool = effects_by_pair.get((obs["original_doi"], obs["report_doi"]), [])
            if not pool:
                continue
            stats["records_with_candidates"] += 1
            ranked = sorted(((feature_agreement(obs, e), e) for e in pool),
                            key=lambda item: (-item[0]["score"], item[1]["effect_uid"]))
            top_score = ranked[0][0]["score"]
            tied = sum(1 for f, _ in ranked if f["score"] == top_score)
            for rank, (features, effect) in enumerate(ranked[:MAX_CANDIDATES_PER_RECORD], start=1):
                reason = ("candidate_after_upstream_conflict" if obs["upstream_effect_id"]
                          else "candidate_without_upstream_id")
                self.add_link(("observatory_record", obs["record_id"]), ("fred_effect", effect["effect_uid"]),
                              "same_effect", "candidate:doi_pair+features",
                              CANDIDATE_MAX_CONFIDENCE * features["score"], "quarantined", reason,
                              {"rank": rank, "candidates_sharing_doi_pair": len(pool),
                               "tied_at_top_score": tied, "features": features,
                               "upstream_effect_id": obs["upstream_effect_id"],
                               "note": "DOI pair + features are not independent justification; review required"})
                stats["candidate_links"] += 1
        return stats

    def containment_links(self) -> dict[str, int]:
        rel_by_pair: dict[tuple[str, str], list[str]] = defaultdict(list)
        for row in self.conn.execute(
                """SELECT r.relationship_id, ow.doi, rw.doi FROM relationships r
                   JOIN works ow ON ow.work_id = r.original_work_id
                   JOIN works rw ON rw.work_id = r.report_work_id"""):
            rel_by_pair[(row[1], row[2])].append(row[0])
        stats = {"accepted": 0, "quarantined": 0}
        records = [("fred_effect", r[0], r[1], r[2]) for r in self.conn.execute(
            "SELECT effect_uid, original_doi, report_doi FROM effect_records")]
        records += [("observatory_record", r[0], r[1], r[2]) for r in self.conn.execute(
            "SELECT record_id, original_doi, report_doi FROM observatory_records")]
        for kind, record_id, doi_o, doi_r in records:
            rels = rel_by_pair.get((doi_o, doi_r), []) if doi_o and doi_r else []
            for rel_id in rels:
                unique = len(rels) == 1
                status = "accepted" if unique else "quarantined"
                reason = ("doi_pair_defines_unique_flora_relationship" if unique
                          else "doi_pair_maps_to_multiple_flora_relationships")
                self.add_link((kind, record_id), ("flora_relationship", rel_id), "part_of", "doi_pair_containment",
                              PART_OF_UNIQUE_CONFIDENCE if unique else round(0.5 / len(rels), 3), status, reason,
                              {"original_doi": doi_o, "report_doi": doi_r, "flora_relationships_for_pair": rels})
                stats[status] += 1
        return stats


def build_crosswalk(conn, run_id: str, timestamp: str, flora_version: str | None,
                    observatory_snapshot: str | None, fred_release: str = FRED_RELEASE) -> dict[str, Any]:
    builder = CrosswalkBuilder(conn, run_id, timestamp, flora_version, observatory_snapshot, fred_release)
    upstream = builder.upstream_links()
    candidates = builder.candidate_links()
    containment = builder.containment_links()
    summary: dict[str, int] = defaultdict(int)
    for row in upstream:
        summary[row["status"]] += 1
    reasons: dict[str, int] = defaultdict(int)
    for row in upstream:
        reasons[row["reason"]] += 1
    return {"upstream_rows": upstream,
            "upstream_summary": {"total": len(upstream), **summary, "by_reason": dict(reasons)},
            "candidates": candidates, "containment": containment}
