"""Tests for the Lighthouse database.

    python -m unittest db/test_db.py      (or: python db/test_db.py)

1. The schema's constraints and triggers reject data that would break 3NF or
   referential integrity.
2. A database built from data/data.json reproduces what the current site shows,
   through the v_classic_* views, apart from the documented clean-ups.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from build import DEFAULT_FLORA_DIR, DEFAULT_FRED_XLSX, build, normalise_doi  # noqa: E402
from load_flora import looks_like_label, merge_titles  # noqa: E402

SCHEMA = (HERE / "schema.sql").read_text(encoding="utf-8")
DATA = ROOT / "data" / "data.json"


def fresh() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con


class ConstraintTests(unittest.TestCase):
    """The schema refuses data that would duplicate facts or break references."""

    def setUp(self):
        self.con = fresh()
        c = self.con
        c.execute("INSERT INTO research_field (name) VALUES ('Psychology')")
        c.execute("INSERT INTO discipline (research_field_id, name) VALUES (1, 'Social Psychology')")
        c.execute("INSERT INTO discipline (research_field_id, name) VALUES (1, 'Cognitive Psychology')")
        c.execute("INSERT INTO subdiscipline (discipline_id, name) VALUES (1, 'Social Psychology')")
        c.execute("INSERT INTO cluster (discipline_id, name) VALUES (1, 'Social cognition')")
        c.execute("INSERT INTO cluster (discipline_id, name) VALUES (2, 'Memory')")
        c.execute("INSERT INTO effect (slug, name, subdiscipline_id) VALUES ('e1', 'Effect one', 1)")
        c.execute("INSERT INTO country (iso2, name) VALUES ('DE', 'Germany')")
        c.execute("INSERT INTO organisation (kind, name) VALUES ('institution', 'Halden Institute of Technology')")
        c.execute("INSERT INTO institution (organisation_id, country_iso2) VALUES (1, 'DE')")
        c.execute("INSERT INTO organisation (parent_id, kind, name) VALUES (1, 'department', 'Psychology')")
        c.execute("INSERT INTO department (organisation_id, slug) VALUES (2, 'psychology')")
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/a', 'Paper A')")
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/b', 'Paper B')")

    def rejects(self, sql: str, params: tuple = ()):
        with self.assertRaises(sqlite3.IntegrityError, msg=sql):
            self.con.execute(sql, params)

    def test_foreign_keys_enforced(self):
        self.rejects("INSERT INTO effect (slug, name, subdiscipline_id) VALUES ('e2', 'x', 999)")

    def test_doi_must_be_normalised(self):
        self.rejects("INSERT INTO work (doi, title) VALUES ('10.1/UPPER', 'x')")
        self.rejects("INSERT INTO work (doi, title) VALUES ('https://doi.org/10.1/x', 'x')")
        self.rejects("INSERT INTO work (doi, title) VALUES ('10.1/a', 'duplicate DOI')")

    def test_works_without_doi_allowed(self):
        self.con.execute("INSERT INTO work (doi, title) VALUES (NULL, 'No DOI 1')")
        self.con.execute("INSERT INTO work (doi, title) VALUES (NULL, 'No DOI 2')")

    def test_cluster_must_match_effect_discipline(self):
        self.con.execute("INSERT INTO effect_cluster VALUES (1, 1, 1)")       # same discipline: fine
        self.rejects("INSERT INTO effect_cluster VALUES (1, 2, 2)")           # Memory is Cognitive Psychology

    def test_institution_root_and_department_child(self):
        self.rejects("INSERT INTO organisation (kind, name) VALUES ('department', 'Orphan department')")
        self.rejects("INSERT INTO organisation (parent_id, kind, name) VALUES (1, 'institution', 'Nested institution')")
        self.rejects("INSERT INTO institution (organisation_id) VALUES (2)")  # 2 is a department

    def test_department_slug_unique_within_institution(self):
        self.con.execute("INSERT INTO organisation (parent_id, kind, name) VALUES (1, 'department', 'Psychology again')")
        self.rejects("INSERT INTO department (organisation_id, slug) VALUES (3, 'psychology')")
        # ...but the same slug is fine at another institution
        self.con.execute("INSERT INTO organisation (kind, name) VALUES ('institution', 'Other University')")
        self.con.execute("INSERT INTO organisation (parent_id, kind, name) VALUES (4, 'department', 'Psychology')")
        self.con.execute("INSERT INTO department (organisation_id, slug) VALUES (5, 'psychology')")

    def test_affiliation_match_method_consistent(self):
        self.con.execute("INSERT INTO raw_affiliation (text) VALUES ('Halden Institute of Technology, Halden')")
        self.rejects("INSERT INTO raw_affiliation_match (raw_affiliation_id, organisation_id, method, parser_version) VALUES (1, 2, 'unassigned', 'v1')")
        self.rejects("INSERT INTO raw_affiliation_match (raw_affiliation_id, organisation_id, method, parser_version) VALUES (1, NULL, 'unit', 'v1')")
        self.con.execute("INSERT INTO raw_affiliation_match (raw_affiliation_id, organisation_id, method, parser_version) VALUES (1, NULL, 'unassigned', 'v1')")

    def test_replication_cannot_replicate_itself(self):
        self.rejects("INSERT INTO replication_link (original_work_id, replicating_work_id, kind) VALUES (1, 1, 'replication')")
        self.con.execute("INSERT INTO replication_link (original_work_id, replicating_work_id, kind) VALUES (1, 2, 'replication')")
        self.rejects("INSERT INTO replication_link (original_work_id, replicating_work_id, kind) VALUES (1, 2, 'replication')")  # same pair twice

    def _vocabulary(self):
        c = self.con
        c.execute("INSERT INTO outcome_dimension VALUES ('replication')")
        c.execute("INSERT INTO outcome_category VALUES ('replication', 'successful', 'Successful', NULL, 1)")
        c.execute("INSERT INTO outcome_category VALUES ('replication', 'failed', 'Failed', NULL, 1)")
        c.execute("INSERT INTO replication_link (original_work_id, replicating_work_id, kind) VALUES (1, 2, 'replication')")

    def test_outcomes_must_come_from_the_vocabulary(self):
        self._vocabulary()
        self.con.execute("INSERT INTO replication_outcome (replication_link_id, dimension, code) VALUES (1, 'replication', 'failed')")
        self.rejects("INSERT INTO replication_outcome (replication_link_id, dimension, code) VALUES (1, 'replication', 'kind of worked')")
        self.rejects("INSERT INTO replication_outcome (replication_link_id, dimension, code) VALUES (1, 'replication', 'successful')")  # one verdict per dimension
        self.rejects("INSERT INTO outcome_alias VALUES ('replication', 'replicated', 'no-such-code')")

    def test_review_status_closed(self):
        self._vocabulary()
        self.con.execute("INSERT INTO replication_link_review (replication_link_id, decided_at, status, reviewer) VALUES (1, '2026-11-27', 'validated', 'curator')")
        self.rejects("INSERT INTO replication_link_review (replication_link_id, decided_at, status, reviewer) VALUES (1, '2026-11-28', 'probably', 'curator')")

    def test_finding_only_tested_by_pairs_of_its_own_paper(self):
        self._vocabulary()
        c = self.con
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/c', 'Paper C')")
        c.execute("INSERT INTO claim (work_id, description) VALUES (1, 'A finding in paper A')")
        c.execute("INSERT INTO claim (work_id, description) VALUES (3, 'A finding in paper C')")
        c.execute("INSERT INTO claim_replication (claim_id, replication_link_id, code) VALUES (1, 1, 'successful')")
        self.rejects("INSERT INTO claim_replication (claim_id, replication_link_id, code) VALUES (2, 1, 'successful')")  # C is not the pair's original

    def test_estimates_belong_to_the_claim_or_its_replications(self):
        self._vocabulary()
        c = self.con
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/c', 'Unrelated paper')")
        c.execute("INSERT INTO estimate_type (code, is_standardised) VALUES ('d', 1)")
        c.execute("INSERT INTO claim (work_id, description) VALUES (1, 'A finding')")
        c.execute("INSERT INTO estimate (claim_id, reported_in_work_id, type_code, value, n) VALUES (1, 1, 'd', 0.8, 56)")    # original
        c.execute("INSERT INTO estimate (claim_id, reported_in_work_id, type_code, value, n) VALUES (1, 2, 'd', 0.05, 410)")  # replication
        self.rejects("INSERT INTO estimate (claim_id, reported_in_work_id, type_code, value) VALUES (1, 3, 'd', 0.3)")       # unrelated paper
        self.rejects("INSERT INTO estimate (claim_id, reported_in_work_id) VALUES (1, 1)")                                   # nothing reported
        self.rejects("INSERT INTO estimate (claim_id, reported_in_work_id, type_code, value) VALUES (1, 1, 'not-a-type', 1)")
        roles = dict(c.execute("SELECT reported_in_work_id, estimate_role FROM v_estimate"))
        self.assertEqual(roles, {1: 'original', 2: 'replication'})

    def test_closed_vocabularies(self):
        self.rejects("INSERT INTO effect_work (effect_id, work_id, role, position) VALUES (1, 1, 'favourite', 1)")
        self.rejects("INSERT INTO integrity_notice (work_id, kind) VALUES (1, 'deleted')")
        self.rejects("INSERT INTO work_practice (work_id, practice, status, method) VALUES (1, 'open_data', 'maybe', 'curated')")

    def test_derived_author_position(self):
        c = self.con
        for name in ('A', 'B', 'C'):
            c.execute("INSERT INTO author (display_name) VALUES (?)", (name,))
        for i in (1, 2, 3):
            c.execute("INSERT INTO authorship (work_id, author_id, author_order) VALUES (1, ?, ?)", (i, i))
        pos = [r[0] for r in c.execute("SELECT author_position FROM v_authorship WHERE work_id = 1 ORDER BY author_order")]
        self.assertEqual(pos, ['first', 'middle', 'last'])
        self.rejects("INSERT INTO authorship (work_id, author_id, author_order) VALUES (1, 1, 4)")   # author twice on one work


@unittest.skipUnless(DATA.exists(), "data/data.json not built; run import_xlsx.py first")
class BuiltFromCurrentData(unittest.TestCase):
    """A database built from the current data serves the current site's content."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / "test.db"
        cls.result = build(DATA, cls.db)
        cls.con = sqlite3.connect(cls.db)
        cls.con.execute("PRAGMA foreign_keys = ON")
        cls.raw = json.loads(DATA.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def test_integrity_check_and_foreign_keys(self):
        self.assertEqual(self.con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.con.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_every_effect_round_trips(self):
        got = {r[0]: r[1:] for r in self.con.execute(
            "SELECT id, name, discipline, sub_discipline, field, coalesce(description, ''), status, clusters_json FROM v_classic_effect ORDER BY sort_key")}
        self.assertEqual(len(got), len(self.raw["effects"]))
        for e in self.raw["effects"]:
            name, disc, sub, field, desc, status, clusters = got[e["id"]]
            self.assertEqual((name, disc, sub, field, desc, status), (e["name"], e["discipline"], e["sub_discipline"], e["field"], e.get("description") or "", e["status"]))
            self.assertEqual(json.loads(clusters), list(dict.fromkeys(e["clusters"])))   # order matters: first = primary

    def test_every_paper_link_is_kept(self):
        """Each (effect, paper, role) in the sheet appears exactly once; duplicates merge, nothing is lost."""
        def key(effect, doi, title, year, role):
            d = normalise_doi(doi)
            return (effect, d) if d else (effect, (title or "").strip().lower(), year, role)
        sheet = {key(p["effect_id"], p["doi"], p["title"], p["year"], p["classification"]) for p in self.raw["papers"]}
        db = Counter()
        for eff, doi, title, year, role in self.con.execute("SELECT effect_id, doi, title, year, classification FROM v_classic_paper"):
            db[key(eff, doi, title, year, role)] += 1
        missing = {k for k in sheet if k not in db}
        # A no-DOI work is keyed by its kept title; rows whose title was unified can differ only there.
        self.assertTrue(all(len(k) == 4 for k in missing), f"links lost: {list(missing)[:5]}")
        self.assertEqual(self.result["counts"]["effect_work"], len(self.raw["papers"]) - len(self.result["report"]["duplicate_links"]))

    def test_one_work_per_doi(self):
        dois = [r[0] for r in self.con.execute("SELECT doi FROM work WHERE doi IS NOT NULL")]
        self.assertEqual(len(dois), len(set(dois)))
        sheet_dois = {normalise_doi(p["doi"]) for p in self.raw["papers"]} - {None}
        self.assertEqual(set(dois), sheet_dois)

    def test_retraction_moved_to_notice(self):
        retracted_sheet = {normalise_doi(p["doi"]) for p in self.raw["papers"] if p.get("retracted")}
        retracted_db = {r[0] for r in self.con.execute(
            "SELECT w.doi FROM integrity_notice n JOIN work w USING (work_id) WHERE n.kind = 'retraction'")}
        self.assertEqual(retracted_db, retracted_sheet)
        flagged = {r[0] for r in self.con.execute("SELECT doi FROM v_classic_paper WHERE retracted = 1")}
        self.assertEqual(flagged, retracted_sheet)

    def test_wikipedia_validation_wording_preserved(self):
        """app.py hides entries whose validation is exactly 'non-related'; the view must keep that wording."""
        values = {r[0] for r in self.con.execute("SELECT DISTINCT validation FROM v_classic_wiki")}
        self.assertLessEqual(values, {"effect article", "more general article", "non-related"})
        with_url = [w for w in self.raw["wikis"] if (w.get("url") or "").strip()]
        self.assertEqual(self.con.execute("SELECT count(*) FROM v_classic_wiki").fetchone()[0], len(with_url))


class TitleMergeRules(unittest.TestCase):
    """When sources disagree on a title, keep the better one and flag only genuine mismatches."""

    def test_labels(self):
        for t in ["Pashler 2021", "Johnson et al.", "Johnson et al. (2014)", "Shariff, A. F., & Norenzayan, A. (2007)"]:
            self.assertTrue(looks_like_label(t), t)
        for t in ["Voting in the 2020 election and beyond", "Knowledge and luck", "Motivation, vision and gender"]:
            self.assertFalse(looks_like_label(t), t)

    def test_decisions(self):
        kind = lambda *a: (merge_titles(*a) or (None, None))[1]  # noqa: E731
        self.assertIsNone(kind("Keep your fingers crossed", "Keep Your Fingers Crossed", True))   # formatting only
        self.assertEqual(kind("Keep Your Fingers Crossed!", "Keep Your Fingers Crossed!: How Superstition Improves Performance", False), "more complete title")
        self.assertIsNone(kind("Keep Your Fingers Crossed!: How Superstition Improves Performance", "Keep Your Fingers Crossed!", True))
        self.assertEqual(kind("Pashler 2021", "Priming of Social Distance?", True), "label replaced by title")
        self.assertEqual(kind("Lake Wobegan be gone! The illusory superiority effect", "Lake Wobegon be gone! The illusory superiority effect", True), "same paper, wording corrected")
        self.assertEqual(kind("Domain-specific Effects of Stereotypes on Performance", "Stereotype Susceptibility: Identity Salience and Shifts", True), "different paper: check the DOI")
        self.assertIsNone(kind("A real title", "Something else entirely", False))                  # a lower-ranked source never overwrites


@unittest.skipUnless(DATA.exists() and (DEFAULT_FLORA_DIR / "flora.csv").exists(), "FLoRA snapshot (../flora-explorer/data) not available")
class BuiltWithFlora(unittest.TestCase):
    """Lighthouse, FLoRA and FReD loaded into one database."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        db = Path(cls.tmp.name) / "flora.db"
        cls.result = build(DATA, db, DEFAULT_FLORA_DIR, DEFAULT_FRED_XLSX if DEFAULT_FRED_XLSX.exists() else None)
        cls.con = sqlite3.connect(db)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def test_integrity(self):
        self.assertEqual(self.con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.con.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_every_flora_row_accounted_for(self):
        r = self.result["report"]
        loaded = self.con.execute("SELECT count(*) FROM replication_link JOIN source_dataset USING (source_dataset_id) WHERE name = 'FLoRA'").fetchone()[0]
        skipped = sum(len(r.get(k, [])) for k in ("flora_duplicate_pairs", "flora_self_pairs", "flora_unidentifiable", "flora_unknown_type"))
        self.assertEqual(loaded + skipped, self.result["input"]["FLoRA rows"])

    def test_every_outcome_mapped(self):
        r = self.result["report"]
        self.assertEqual(r.get("flora_unmapped_outcomes", []) + r.get("fred_unmapped_outcomes", []), [])

    def test_one_work_per_doi_across_sources(self):
        n, distinct = self.con.execute("SELECT count(doi), count(DISTINCT doi) FROM work").fetchone()
        self.assertEqual(n, distinct)

    def test_lighthouse_content_unchanged(self):
        self.assertEqual(self.con.execute("SELECT count(*) FROM v_classic_effect").fetchone()[0], len(json.loads(DATA.read_text(encoding="utf-8"))["effects"]))
        self.assertEqual(self.con.execute("SELECT count(*) FROM v_classic_paper").fetchone()[0], self.result["counts"]["effect_work"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
