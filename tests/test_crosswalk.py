"""Crosswalk, validation/quarantine, coverage projection, and dossier API tests."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from build_lighthouse_mvp import (
    import_flora, import_fred, import_observatory, upsert_source, validate_sources,
)
from lighthouse_crosswalk import build_crosswalk
from lighthouse_data import LighthouseStore, connect, init_db
from lighthouse_validation import Finding, apply_review_ledger, record_decision, review_link, validate_record

SNAP = "snap.csv"


def rec(n):
    return f"observatory:{SNAP}:{n}"


def fred(uid, legacy, doi_o, doi_r, desc, n_r="100", **extra):
    return {"effect_uid": uid, "effect_id": legacy, "doi_o": doi_o, "doi_r": doi_r,
            "description": desc, "n_o": "40", "n_r": n_r, "year_o": "2000", "year_r": "2015", **extra}


def obs(doi_o, doi_r, desc, upstream="", n_r="100", **extra):
    return {"original_url": f"https://doi.org/{doi_o}" if doi_o else "",
            "replication_url": f"https://doi.org/{doi_r}" if doi_r else "",
            "description": desc, "original_n": "40", "replication_n": n_r,
            "upstream_effect_id": upstream, "validated": "yes", **extra}


FLORA = [
    {"id": "FLORA-000001", "doi_o": "10.1/orig", "doi_r": "10.1/manylabs", "type": "replication"},
    {"id": "FLORA-000002", "doi_o": "10.2/orig", "doi_r": "10.2/rep", "type": "replication"},
    # Duplicate DOI pair: replication and reproduction rows for the same papers.
    {"id": "FLORA-000003", "doi_o": "10.3/orig", "doi_r": "10.3/rep", "type": "replication"},
    {"id": "FLORA-000004", "doi_o": "10.3/orig", "doi_r": "10.3/rep", "type": "reproduction"},
]
FRED = [
    # Three effects from one multi-lab paper pair; legacy IDs are release-specific.
    fred("fe00001", "11", "10.1/orig", "10.1/manylabs", "anchoring effect", n_r="500"),
    fred("fe00002", "12", "10.1/orig", "10.1/manylabs", "sunk cost effect", n_r="510"),
    fred("fe00003", "13", "10.1/orig", "10.1/manylabs", "gain loss framing", n_r="520"),
    fred("fe00004", "21", "10.2/orig", "10.2/rep", "priming words slow walking"),
    fred("fe00005", "31", "10.3/orig", "10.3/rep", "ego depletion"),
    # Invalid p-value -> validation reject -> quarantined and excluded from counts.
    fred("fe00006", "41", "10.2/orig", "10.2/rep", "invalid record", pval_value_r="1.7"),
]
OBS = [
    obs("10.1/orig", "10.1/manylabs", "anchoring effect", "fred:11", n_r="500"),   # row 2 accept
    obs("10.1/orig", "10.1/manylabs", "sunk cost effect", "fred:12", n_r="510"),   # row 3 accept
    obs("10.1/orig", "10.1/manylabs", "gain loss framing", "fred:13", n_r="520"),  # row 4 accept
    obs("10.1/orig", "10.1/manylabs", "anchoring effect lab 7", "", n_r="55"),     # row 5 candidate only
    obs("10.1/orig", "10.1/manylabs", "anchoring effect lab 9", "", n_r="61"),     # row 6 candidate only
    obs("10.2/orig", "10.9/other", "priming words slow walking", "fred:21"),       # row 7 report DOI disagrees
    obs("10.2/orig", "10.2/rep", "priming", "fred:999"),                           # row 8 ID missing in release
    obs("10.3/orig", "10.3/rep", "ego depletion", "fred:31"),                      # row 9 accept, ambiguous FLoRA
]


def build_fixture(directory: str) -> Path:
    db = Path(directory) / "xw.sqlite"
    with closing(init_db(db)) as conn:
        for source in ("flora", "fred", "observatory", "openalex"):
            upsert_source(conn, source, source, "u", "CC BY 4.0", "t")
        import_flora(conn, FLORA, "t", 0)
        import_fred(conn, FRED, "t", 0)
        import_observatory(conn, OBS, "t", 0, SNAP)
        validate_sources(conn, "run-1", "t", FLORA, FRED, OBS, SNAP)
        result = build_crosswalk(conn, "run-1", "t", "flora-test", SNAP, "test-release")
        # OpenAlex-style author/institution touching two DOIs.
        wid = lambda doi: conn.execute("SELECT work_id FROM works WHERE doi=?", (doi,)).fetchone()[0]  # noqa: E731
        conn.execute("INSERT INTO persons VALUES('A1','A1',NULL,'Ada Author','openalex-id',1.0)")
        conn.execute("INSERT INTO organizations VALUES('I1','I1',NULL,'Example U','NL','education','openalex-id',1.0)")
        for doi in ("10.1/manylabs", "10.2/rep"):
            conn.execute("INSERT INTO authorships VALUES(?,?,?,?,?)", (wid(doi), "A1", 1, 0, "[]"))
            conn.execute("INSERT INTO affiliations VALUES(?,?,?,?,?)", (wid(doi), "A1", "I1", "openalex", 1.0))
        conn.commit()
    build_fixture.result = result
    return db


def links(db, **where):
    clause = " AND ".join(f"{k}=?" for k in where)
    with closing(connect(db)) as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM crosswalk_links WHERE {clause}", tuple(where.values()))]


class CrosswalkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = build_fixture(self.tmp.name)
        self.result = build_fixture.result

    def tearDown(self):
        self.tmp.cleanup()

    def upstream(self, row):
        found = links(self.db, left_id=rec(row), method="upstream_effect_id+doi_pair")
        return found[0] if found else None

    def test_upstream_legacy_id_resolves_to_permanent_effect_uid(self):
        link = self.upstream(2)
        self.assertEqual(link["right_type"], "fred_effect")
        self.assertEqual(link["right_id"], "fe00001")  # permanent ID, never the legacy "11"
        self.assertEqual(link["status"], "accepted")
        self.assertEqual(link["fred_release"], "test-release")
        self.assertEqual(link["observatory_snapshot"], SNAP)
        evidence = json.loads(link["evidence"])
        self.assertEqual(evidence["legacy_effect_id"], "11")
        self.assertTrue(evidence["original_doi_agrees"] and evidence["report_doi_agrees"])

    def test_link_ids_are_deterministic_across_rebuilds(self):
        with tempfile.TemporaryDirectory() as other:
            again = build_fixture(other)
            first = {l["link_id"] for l in links(self.db, link_kind="same_effect")}
            second = {l["link_id"] for l in links(again, link_kind="same_effect")}
            self.assertEqual(first, second)

    def test_doi_disagreement_and_missing_id_are_quarantined(self):
        link = self.upstream(7)
        self.assertEqual(link["status"], "quarantined")
        self.assertEqual(link["reason"], "doi_disagreement_report")
        self.assertIsNone(self.upstream(8))
        with closing(connect(self.db)) as conn:
            q = conn.execute("SELECT reason FROM quarantine_records WHERE subject_id=?", (rec(8),)).fetchone()
        self.assertEqual(q[0], "upstream_id_not_in_release")
        summary = self.result["upstream_summary"]
        self.assertEqual((summary["total"], summary["accepted"], summary["quarantined"]), (6, 4, 2))

    def test_doi_pair_alone_never_accepts(self):
        for row in (5, 6):
            candidates = links(self.db, left_id=rec(row), method="candidate:doi_pair+features")
            self.assertEqual(len(candidates), 3)  # one per FReD effect sharing the pair
            self.assertTrue(all(c["status"] == "quarantined" for c in candidates))
            self.assertTrue(all(c["confidence"] <= 0.6 for c in candidates))
        self.assertFalse(links(self.db, method="candidate:doi_pair+features", status="accepted"))

    def test_one_to_many_and_many_to_many(self):
        contained = links(self.db, right_id="FLORA-000001", link_kind="part_of", status="accepted")
        self.assertEqual({l["left_id"] for l in contained if l["left_type"] == "fred_effect"},
                         {"fe00001", "fe00002", "fe00003"})
        ambiguous = links(self.db, left_id="fe00005", link_kind="part_of")
        self.assertEqual({l["right_id"] for l in ambiguous}, {"FLORA-000003", "FLORA-000004"})
        self.assertTrue(all(l["status"] == "quarantined" for l in ambiguous))
        # Observatory record row 9 is the same effect as fe00005 AND part of two relationships.
        self.assertEqual(self.upstream(9)["status"], "accepted")
        self.assertEqual(len(links(self.db, left_id=rec(9), link_kind="part_of")), 2)

    def test_multi_lab_rows_are_not_deduplicated(self):
        cov = LighthouseStore(self.db).work("10.1/manylabs")["coverage"]
        self.assertEqual(cov["source_counts"], {"flora_relationships": 1, "fred_effects": 3, "observatory_records": 5})
        units = cov["unique_effect_level_units"]
        # 3 FReD effects merged with their 3 Observatory rows + 2 unresolved lab rows kept separate.
        self.assertEqual(units["count"], 5)
        self.assertEqual(units["fred_and_observatory"], 3)
        self.assertEqual(units["observatory_only"], 2)
        self.assertEqual(units["range_if_unresolved_candidates_resolved"], [3, 5])
        self.assertFalse(cov["source_counts_are_additive"])

    def test_quarantined_matches_and_rejected_records_are_excluded_from_unique_counts(self):
        cov = LighthouseStore(self.db).work("10.2/orig")["coverage"]
        self.assertEqual(cov["source_counts"]["fred_effects"], 2)
        self.assertEqual(cov["excluded"]["validation_rejected"]["fred_effect"], 1)  # fe00006 p=1.7
        units = cov["unique_effect_level_units"]
        # fe00004 alone; row 7 (quarantined link) and row 8 (missing ID) stay separate.
        self.assertEqual(units["fred_and_observatory"], 0)
        self.assertEqual(units["count"], 3)
        self.assertGreaterEqual(cov["unresolved"]["quarantined_links"], 1)

    def test_validation_findings_are_source_neutral(self):
        self.assertEqual([f.rule_id for f in validate_record("fred", {"effect_uid": "", "doi_o": "10.1/a", "doi_r": "10.1/a"})
                          if f.severity == "reject"], ["permanent_id_missing", "doi_self_pair"])
        self.assertIn("vocabulary_variant", [f.rule_id for f in validate_record("observatory", {"validated": "partially"})])
        with self.assertRaises(ValueError):
            Finding("x", "f", None, "fatal", "bad severity")

    def test_history_is_immutable_and_status_requires_a_decision(self):
        link = self.upstream(7)
        with closing(connect(self.db)) as conn:
            for sql in ("UPDATE decision_history SET actor='x'", "DELETE FROM decision_history",
                        "UPDATE validation_events SET severity='info'", "DELETE FROM validation_events",
                        "DELETE FROM crosswalk_links",
                        f"UPDATE crosswalk_links SET status='accepted' WHERE link_id='{link['link_id']}'",
                        f"UPDATE crosswalk_links SET confidence=1 WHERE link_id='{link['link_id']}'"):
                with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                    conn.execute(sql)
            with self.assertRaises(ValueError):
                record_decision(conn, "crosswalk_link", link["link_id"], "accepted",
                                action="reviewer_accept", actor="r", rationale=" ")
            review_link(conn, link["link_id"], False, "reviewer@example", "report DOI is a different paper")
            conn.commit()
        history = LighthouseStore(self.db).decisions("crosswalk_link", link["link_id"])
        self.assertEqual([h["status_after"] for h in history], ["quarantined", "rejected"])
        self.assertEqual(links(self.db, link_id=link["link_id"])[0]["status"], "rejected")

    def test_review_ledger_replays_and_logs_orphans(self):
        link = links(self.db, left_id=rec(5), method="candidate:doi_pair+features")[0]
        ledger = Path(self.tmp.name) / "decisions.jsonl"
        ledger.write_text("\n".join(json.dumps(e) for e in (
            {"link_id": link["link_id"], "decision": "accept", "actor": "r", "rationale": "lab 7 is anchoring"},
            {"link_id": "xw-missing", "decision": "reject", "actor": "r", "rationale": "gone"})), encoding="utf-8")
        with closing(connect(self.db)) as conn:
            stats = apply_review_ledger(conn, ledger, "run-2")
            conn.commit()
        self.assertEqual(stats, {"applied": 1, "orphaned": 1, "invalid": 0})
        cov = LighthouseStore(self.db).work("10.1/manylabs")["coverage"]
        self.assertEqual(cov["unique_effect_level_units"]["count"], 4)  # reviewer-accepted link now merges

    def test_invalid_review_ledger_entry_never_defaults_to_rejection(self):
        link = links(self.db, left_id=rec(5), method="candidate:doi_pair+features")[0]
        ledger = Path(self.tmp.name) / "invalid-decisions.jsonl"
        ledger.write_text(json.dumps({
            "link_id": link["link_id"], "decision": "approve", "actor": "reviewer",
            "rationale": "a typo must not become a rejection",
        }) + "\n", encoding="utf-8")
        with closing(connect(self.db)) as conn:
            stats = apply_review_ledger(conn, ledger, "run-invalid")
            status = conn.execute(
                "SELECT status FROM crosswalk_links WHERE link_id=?", (link["link_id"],)
            ).fetchone()[0]
            invalid = conn.execute(
                "SELECT COUNT(*) FROM validation_events WHERE rule_id='invalid_review_decision'"
            ).fetchone()[0]
            conn.commit()
        self.assertEqual(stats, {"applied": 0, "orphaned": 0, "invalid": 1})
        self.assertEqual(status, "quarantined")
        self.assertEqual(invalid, 1)


class DossierApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import create_app
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = build_fixture(cls.tmp.name)
        cls.issues = Path(cls.tmp.name) / "issues" / "issue_reports.jsonl"
        app = create_app(Path(cls.tmp.name) / "absent.json", cls.db, cls.issues)
        app.testing = True
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_paper_dossier_exposes_coverage_and_crosswalk(self):
        body = self.client.get("/api/dossier/paper/10.1/manylabs").get_json()
        self.assertIn("coverage", body)
        self.assertIn("evidence_summary", body)
        self.assertEqual(body["evidence_summary"]["distinct_linked_report_dois"], 0)
        self.assertEqual(len(body["evidence_summary"]["linked_works"]), 1)
        self.assertGreater(body["evidence_summary"]["roles"]["report"], 0)
        self.assertTrue(body["evidence_summary"]["dimensions"])
        self.assertEqual(body["coverage"]["unique_effect_level_units"]["count"], 5)
        self.assertTrue(all("crosswalk" in r for r in body["observatory_records"]))
        self.assertTrue(any("not additive" in w for w in body["coverage"]["warnings"]))

    def test_author_and_institution_dossiers_have_coverage_and_no_ranking_warning(self):
        for url in ("/api/dossier/author/A1", "/api/dossier/institution/I1"):
            cov = self.client.get(url).get_json()["coverage"]
            self.assertEqual(cov["source_counts"]["fred_effects"], 5)
            self.assertTrue(any("must not be used to rank" in w for w in cov["warnings"]))
            self.assertIn("range_if_unresolved_candidates_resolved", cov["unique_effect_level_units"])

    def test_crosswalk_routes(self):
        summary = self.client.get("/api/crosswalk/summary").get_json()
        self.assertTrue(summary["by_method"])
        quarantined = self.client.get("/api/crosswalk/links?status=quarantined&limit=500").get_json()
        self.assertTrue(quarantined and all(l["status"] == "quarantined" for l in quarantined))
        self.assertEqual(self.client.get("/api/crosswalk/links?status=bogus").status_code, 400)
        link_id = quarantined[0]["link_id"]
        history = self.client.get(f"/api/decisions/crosswalk_link/{link_id}").get_json()
        self.assertEqual(history[0]["status_after"], "quarantined")
        self.assertTrue(self.client.get(f"/api/validation/{rec(8)}").get_json())

    def test_report_issue_form_is_prefilled_and_persists_locally(self):
        page = self.client.get("/report-issue?entity_type=fred_effect&entity_id=fe00001&field=n_r"
                               "&value=500&source=FReD&category=wrong_value").get_data(as_text=True)
        self.assertIn('value="fe00001"', page)
        self.assertIn('value="fred_effect" selected', page)
        self.assertIn('value="wrong_value" selected', page)
        ok = self.client.post("/api/report-issue", json={
            "entity_type": "fred_effect", "entity_id": "fe00001", "field": "n_r", "value": "500",
            "source": "FReD", "category": "wrong_value", "description": "Table 2 reports 520."})
        self.assertEqual(ok.status_code, 201)
        self.assertFalse(ok.get_json()["sent_externally"])
        saved = [json.loads(l) for l in self.issues.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(saved[-1]["entity_id"], "fe00001")
        bad = self.client.post("/api/report-issue", json={"entity_type": "nope", "category": "x"})
        self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
