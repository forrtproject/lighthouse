"""Tests for the Lighthouse database. Run: python db/test_db.py"""
from __future__ import annotations

import csv
import json
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from build import DEFAULT_FLORA_DIR, DEFAULT_FRED, RELEASED_FLORA, RELEASED_FRED, build, normalise_doi  # noqa: E402
from erase import NotFound, erase  # noqa: E402
from load_flora import COPYRIGHTED_COLUMNS, DERIVED_COLUMNS, clean, looks_like_label, merge_titles, read_rows, to_float  # noqa: E402
from ingest import Cache, fetch, fetch_by_doi, plan  # noqa: E402
from register import REGISTER, NotAllowed, require_open  # noqa: E402
from suppression import Suppressions  # noqa: E402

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
        c.execute("INSERT INTO organisation (name) VALUES ('Halden Institute of Technology')")
        c.execute("INSERT INTO institution (organisation_id, country_iso2) VALUES (1, 'DE')")
        c.execute("INSERT INTO organisation (parent_id, name) VALUES (1, 'Psychology')")
        c.execute("INSERT INTO department (organisation_id, slug) VALUES (2, 'psychology')")
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/a', 'Paper A')")
        c.execute("INSERT INTO work (doi, title) VALUES ('10.1/b', 'Paper B')")

    def rejects(self, sql: str, params: tuple = ()):
        with self.assertRaises(sqlite3.IntegrityError, msg=sql):
            self.con.execute(sql, params)

    def test_structure_document_matches_the_schema(self):
        rows = {}
        for line in (HERE / "STRUCTURE.md").read_text(encoding="utf-8").splitlines():
            if line.startswith("| `"):
                name, *cells = (x.strip() for x in line.strip("|").split("|"))
                rows[name.strip("`")] = [c.split(" → ")[0].strip("*") for c in cells[-1].split(", ")]
        objects = dict(self.con.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"))
        self.assertEqual(set(rows), set(objects))
        for name, kind in objects.items():
            if kind == "table":
                self.assertEqual(rows[name], [r[1] for r in self.con.execute(f"PRAGMA table_xinfo({name})")], name)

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
        self.rejects("INSERT INTO institution (organisation_id) VALUES (2)")  # 2 is a department
        self.rejects("INSERT INTO department (organisation_id, slug) VALUES (1, 'root')")
        self.con.execute("INSERT INTO organisation (parent_id, name) VALUES (2, 'Lab inside a department')")
        self.rejects("INSERT INTO department (organisation_id, slug) VALUES (3, 'lab')")
        self.assertEqual([r[0] for r in self.con.execute("SELECT kind FROM v_organisation WHERE organisation_id < 3 ORDER BY organisation_id")],
                         ["institution", "department"])

    def test_department_slug_unique_within_institution(self):
        self.con.execute("INSERT INTO organisation (parent_id, name) VALUES (1, 'Psychology again')")
        self.rejects("INSERT INTO department (organisation_id, slug) VALUES (3, 'psychology')")
        # ...but the same slug is fine at another institution
        self.con.execute("INSERT INTO organisation (name) VALUES ('Other University')")
        self.con.execute("INSERT INTO organisation (parent_id, name) VALUES (4, 'Psychology')")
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
        c.execute("INSERT INTO source (name) VALUES ('Test source')")
        c.execute("INSERT INTO source_dataset (source_id, retrieved_at) VALUES (1, '2026-12-15')")
        for i in (1, 2):
            c.execute("INSERT INTO source_record (source_dataset_id, record_key) VALUES (1, ?)", (f"r{i}",))
            c.execute("INSERT INTO replication_link_source VALUES (?, 1)", (i,))

    def test_outcomes_must_come_from_the_vocabulary(self):
        self._vocabulary()
        self.con.execute("INSERT INTO replication_outcome (source_record_id, dimension, code) VALUES (1, 'replication', 'failed')")
        self.rejects("INSERT INTO replication_outcome (source_record_id, dimension, code) VALUES (1, 'replication', 'kind of worked')")
        self.rejects("INSERT INTO replication_outcome (source_record_id, dimension, code) VALUES (1, 'replication', 'successful')")  # one verdict per dimension
        self.con.execute("INSERT INTO replication_outcome (source_record_id, dimension, code) VALUES (2, 'replication', 'successful')")
        self.assertEqual(self.con.execute("SELECT code FROM v_replication_outcome").fetchall(), [("failed",)])   # disagreement kept, first record shown
        self.assertEqual(self.con.execute("SELECT replications, failed, succeeded FROM v_work_replication").fetchall(), [(1, 1, 0)])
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
        c.execute("INSERT INTO claim_replication (claim_id, source_record_id, code) VALUES (1, 1, 'successful')")
        self.rejects("INSERT INTO claim_replication (claim_id, source_record_id, code) VALUES (2, 2, 'successful')")  # C is not the pair's original
        c.execute("INSERT INTO estimate (claim_id, reported_in_work_id, n) VALUES (1, 1, 50)")
        c.execute("INSERT INTO estimate (claim_id, reported_in_work_id, n) VALUES (2, 3, 60)")
        c.execute("INSERT INTO claim_replication_estimate VALUES (1, 1)")
        self.rejects("INSERT INTO claim_replication_estimate VALUES (1, 2)")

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
        cls.flora = RELEASED_FLORA if RELEASED_FLORA.exists() else DEFAULT_FLORA_DIR / "flora.csv"
        cls.fred = RELEASED_FRED if RELEASED_FRED.exists() else DEFAULT_FRED
        cls.result = build(DATA, db, DEFAULT_FLORA_DIR, cls.fred, cls.flora)
        cls.con = sqlite3.connect(db)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def test_integrity(self):
        self.assertEqual(self.con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.con.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_every_row_has_a_record(self):
        for source, path in (("FLoRA", self.flora), ("FReD", self.fred)):
            if path.exists():
                n = self.con.execute("SELECT count(*) FROM source_record JOIN source_dataset USING (source_dataset_id) JOIN source USING (source_id) "
                                     "WHERE name = ?", (source,)).fetchone()[0]
                self.assertEqual(n, self.result["input"][f"{source} rows"])

    def test_every_cell_is_stored_somewhere(self):
        held = set()
        for (table,) in self.con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in self.con.execute(f"SELECT * FROM {table}"):
                held |= {str(x).strip() for x in row if x is not None}
        numbers = {to_float(x) for x in held} - {None}
        # Stored as codes, split into rows, or normalised; checked by the fixture tests below.
        converted = {"type", "tags", "outcome", "outcome_quote", "outcome_quote_source", "nested_o", "nested_r", "author_o", "author_r", "doi_o", "doi_r", "url_o", "url_r", "outcome_replication",
                     "outcome_computation", "outcome_robustness", "reported_success", "pval_type_o", "pval_type_r", "pval_tails_o", "pval_tails_r"}
        lost = set()
        for path in (self.flora, self.fred):
            for row in read_rows(path, {"", "na"}) if path.exists() else []:
                for k, x in row.items():
                    if x and k not in converted | DERIVED_COLUMNS | COPYRIGHTED_COLUMNS and clean(x, {"nan", "none", "null", "n/a", "#n/a"}) and x not in held:
                        if to_float(x) not in numbers:
                            lost.add((k, x[:60]))
        self.assertEqual(lost, set())

    def test_unmapped_outcomes_are_marked_and_kept_raw(self):
        unmapped = self.result["report"].get("flora_unmapped_outcomes", [])
        for x in unmapped:
            record = self.con.execute("SELECT source_record_id FROM source_record JOIN source_dataset USING (source_dataset_id) JOIN source USING (source_id) "
                                      "WHERE name = 'FLoRA' AND record_key = ?", (x["record"],)).fetchone()
            self.assertEqual(self.con.execute("SELECT code FROM replication_outcome WHERE source_record_id = ? AND dimension = ?",
                                              (*record, x["dimension"])).fetchone(), ("unrecognised",))
            self.assertIn((x["value"],), self.con.execute("SELECT value FROM source_value WHERE source_record_id = ?", record).fetchall())

    def test_one_work_per_doi_across_sources(self):
        n, distinct = self.con.execute("SELECT count(doi), count(DISTINCT doi) FROM work").fetchone()
        self.assertEqual(n, distinct)

    def test_lighthouse_content_unchanged(self):
        self.assertEqual(self.con.execute("SELECT count(*) FROM v_classic_effect").fetchone()[0], len(json.loads(DATA.read_text(encoding="utf-8"))["effects"]))
        self.assertEqual(self.con.execute("SELECT count(*) FROM v_classic_paper").fetchone()[0], self.result["counts"]["effect_work"])


def people(*names):
    return json.dumps([{"given": g, "family": f, "sequence": "additional" if i else "first"} for i, (g, f) in enumerate(names)])


class SmallSources(unittest.TestCase):
    """Three papers: A (doi 10.1234/a) is replicated by B and C. The sheet links A to one effect and C to another."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        effect = {"discipline": "Social", "sub_discipline": "Social", "field": "Psychology", "status": "mixed", "clusters": ["Priming"]}
        paper = {"classification": "foundational", "year": 2001}
        (self.dir / "data.json").write_text(json.dumps({
            "effects": [{**effect, "id": "e1", "name": "E1", "description": "one"}, {**effect, "id": "e2", "name": "E2", "description": "two"}],
            "papers": [{**paper, "effect_id": "e1", "doi": "10.1234/a", "title": "Paper about alpha", "apa": "Zed, Y., & Ames, A. (2001). Paper about alpha."},
                       {**paper, "effect_id": "e1", "doi": "", "title": "Undated note", "apa": "Ames, A. Undated note."},
                       {**paper, "effect_id": "e2", "doi": "10.1234/c", "title": "Paper about gamma", "apa": ""}],
            "wikis": [{"effect_id": "e1", "url": "https://en.wikipedia.org/wiki/One", "title": "One", "validation": "effect article", "pageid": 7}]}))
        category = lambda key, *aliases: {"key": key, "label": key, "assessed": key != "unrecognised", "aliases": aliases}  # noqa: E731
        (self.dir / "outcome_vocabulary.json").write_text(json.dumps({
            "missing_markers": ["NA"], "replication": [category("successful"), category("failed"), category("unrecognised")],
            "computational": [category("reproduced")], "robustness": [category("robust")]}))
        a = {"doi_o": "10.1234/A", "title_o": "Paper about alpha", "author_o": people(("Yara", "Zed"), ("Ann", "Ames")), "year_o": "2001",
             "journal_o": "J Alpha", "volume_o": "12", "abstract_r": "Copyrighted abstract"}
        b = {"doi_r": "10.1234/b", "title_r": "Beta tests alpha", "author_r": people(("Bo", "Beck")), "year_r": "2010", "journal_r": "J Beta"}
        c = {"doi_r": "10.1234/c", "title_r": "Paper about gamma", "author_r": people(("Cy", "Cole"), ("Yara", "Zed")), "year_r": "2012", "journal_r": "J Beta"}
        self.csv("flora.csv", [
            {**a, **b, "id": "F1", "type": "replication", "outcome_replication": "failed", "apa_ref_o": "Zed & Ames (2001)", "author_overlap": "0",
             "outcome": "failed", "outcome_replication_quote": "no effect", "outcome_quote": "a different quote"},
            {**a, **c, "id": "F2", "type": "replication", "outcome_replication": "cannot_be_determined", "author_overlap": "1"}])
        finding = {"description": "Alpha raises beta", "tags": "alpha, beta", "n_o": "50", "es_value_o": "0.80", "es_type_o": "d", "study_o": "1"}
        self.csv("fred.csv", [
            {**a, **b, **finding, "effect_uid": "fe1", "n_r": "400", "es_value_r": "0.05", "es_type_r": "d", "reported_success": "failed", "study_r": "1"},
            {**a, **b, **finding, "effect_uid": "fe2", "n_r": "410", "es_value_r": "F(1, 408) = 9", "es_type_r": "test statistic", "reported_success": "successful", "study_r": "2"},
            {**a, **c, "description": "Alpha lowers delta", "effect_uid": "fe3", "n_r": "90", "pval_value_r": "1.7", "reported_success": "successful"},
            {**a, "doi_r": "10.1234/a", "effect_uid": "fe4", "description": "pair of a paper with itself"}])
        self.suppressions = self.dir / "suppressions.json"
        self.db = self.build("first.db")

    def csv(self, name, rows):
        with (self.dir / name).open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), restval="NA")
            w.writeheader()
            w.writerows(rows)

    def build(self, name):
        build(self.dir / "data.json", self.dir / name, self.dir, self.dir / "fred.csv", None, Suppressions(self.suppressions),
              self.dir / "raw", self.dir / "notices.csv")
        return self.dir / name

    def query(self, sql, *params, db=None):
        con = sqlite3.connect(db or self.db)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def erase(self, kind, apply=True, **args):
        return erase(self.db, Suppressions(self.suppressions), kind, apply, self.dir / "raw", **{"reason": "test", "reference": None, **args})

    def content(self, db):
        """Table contents without surrogate keys, to compare an erased database with a rebuilt one."""
        exact = ["SELECT doi FROM work", "SELECT slug FROM effect", "SELECT record_key FROM source_record", "SELECT name FROM keyword",
                 "SELECT description FROM claim", "SELECT n, value, value_reported FROM estimate", "SELECT url FROM wikipedia_article",
                 "SELECT record_key, code FROM claim_replication JOIN source_record USING (source_record_id)"]
        enriched = ["SELECT name FROM venue", "SELECT doi, given_name, family_name, position FROM byline_author JOIN work USING (work_id)",
                    "SELECT doi, format, text FROM work_reference JOIN work USING (work_id)"]
        return tuple({q: Counter(self.query(q, db=db)) for q in qs} for qs in (exact, enriched))

    def assert_gone(self, *terms):
        """Absent from the file itself, not just from queries, and still absent after a rebuild."""
        rebuilt = self.build("rebuilt.db")
        (exact, enriched), (exact_rebuilt, enriched_rebuilt) = self.content(self.db), self.content(rebuilt)
        self.assertEqual(exact, exact_rebuilt)
        for q, rows in enriched_rebuilt.items():   # a rebuild also loses what erased rows said about papers that remain
            self.assertEqual(rows - enriched[q], Counter(), q)
        for db in (self.db, rebuilt):
            self.assertEqual(self.query("PRAGMA foreign_key_check", db=db), [])
            for t in terms:
                self.assertNotIn(t.encode(), db.read_bytes())
        for t in terms:
            self.assertNotIn(t, self.suppressions.read_text())

    def test_both_sources_support_one_pair(self):
        self.assertEqual(self.query("SELECT count(*) FROM replication_link"), [(2,)])
        self.assertEqual(self.query("SELECT count(*) FROM replication_link_source"), [(5,)])

    def test_findings_keep_every_verdict_and_share_the_original_estimate(self):
        self.assertEqual(self.query("SELECT record_key, code FROM claim_replication JOIN source_record USING (source_record_id) ORDER BY 1"),
                         [("fe1", "failed"), ("fe2", "successful"), ("fe3", "successful")])
        self.assertEqual(self.query("SELECT n, value, value_reported, estimate_role FROM v_estimate WHERE claim_id = 1 ORDER BY n"),
                         [(50, 0.8, None, "original"), (400, 0.05, None, "replication"), (410, None, "F(1, 408) = 9", "replication")])

    def test_values_without_a_column_are_kept(self):
        left = {(k, f): v for k, f, v in self.query("SELECT record_key, field, value FROM source_value JOIN source_record USING (source_record_id)")}
        self.assertEqual(left[("F2", "outcome_replication")], "cannot_be_determined")
        self.assertEqual(left[("fe3", "pval_value_r")], "1.7")
        self.assertEqual(left[("fe4", "description")], "pair of a paper with itself")
        self.assertEqual(left[("F1", "outcome_quote")], "a different quote")
        self.assertNotIn(("F1", "outcome"), left)
        self.assertNotIn(("F1", "volume_o"), left)

    def test_authors_are_rows_and_overlap_is_derived(self):
        self.assertEqual(self.query("SELECT DISTINCT position, given_name, family_name FROM byline_author JOIN work USING (work_id) WHERE doi = '10.1234/c' ORDER BY 1"),
                         [(1, "Cy", "Cole"), (2, "Yara", "Zed")])
        self.assertEqual(self.query("SELECT author_overlap_pct FROM v_author_overlap ORDER BY 1"), [(0.0,), (50.0,)])

    def test_dry_run_changes_nothing(self):
        before = self.db.read_bytes()
        self.assertEqual(self.erase("work", apply=False, identifier="10.1234/a")["deleted"]["replication_link"], 2)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertFalse(self.suppressions.exists())

    def test_unknown_entry_is_an_error(self):
        for kind, args in (("work", {"identifier": "10.1234/none"}), ("record", {"source": "FReD", "key": "fe9"}),
                           ("effect", {"slug": "none"}), ("author", {"names": ["No One"], "orcids": []})):
            with self.assertRaises(NotFound):
                self.erase(kind, **args)

    def test_erase_original_work(self):
        self.erase("work", identifier="https://doi.org/10.1234/A")
        self.assertEqual(self.query("SELECT doi FROM work ORDER BY 1"), [(None,), ("10.1234/c",)])   # C is still cited by the sheet; B was only here for A
        self.assert_gone("10.1234/a", "10.1234/A", "Paper about alpha", "Alpha raises beta", "Beck")

    def test_erase_replicating_work_keeps_the_original(self):
        self.erase("work", identifier="10.1234/b")
        self.assertEqual(self.query("SELECT description FROM claim"), [("Alpha lowers delta",)])
        self.assert_gone("10.1234/b", "Beta tests alpha")

    def test_erase_work_without_doi(self):
        self.erase("work", identifier=str(self.query("SELECT work_id FROM work WHERE doi IS NULL")[0][0]))
        self.assert_gone("Undated note")

    def test_erase_author(self):
        self.erase("author", names=["yara  zed"], orcids=[])
        self.assertEqual(self.query("SELECT DISTINCT position, family_name FROM byline_author JOIN work USING (work_id) WHERE doi = '10.1234/a' ORDER BY 1"), [(1, None), (2, "Ames")])
        self.assertEqual(self.query("SELECT count(*) FROM work"), [(4,)])
        self.assertEqual(self.query("SELECT max(author_overlap_pct) FROM v_author_overlap"), [(50.0,)])
        self.assert_gone("Yara", "Zed")

    def test_similar_names_are_pointed_out(self):
        self.assertEqual(self.erase("author", apply=False, names=["Ann Ames"], orcids=[])["similar"], [])
        con = sqlite3.connect(self.db)
        con.execute("UPDATE byline_author SET given_name = 'A.' WHERE family_name = 'Ames' AND source_dataset_id = (SELECT min(source_dataset_id) FROM byline_author)")
        con.commit()
        con.close()
        self.assertEqual(self.erase("author", apply=False, names=["Ann Ames"], orcids=[])["similar"], [("A. Ames", 1)])

    def test_erase_record(self):
        self.erase("record", source="fred", key="fe1")
        self.assertEqual(self.query("SELECT n FROM estimate ORDER BY n"), [(50,), (90,), (410,)])   # fe2 still rests on the original estimate
        self.assert_gone("fe1")

    def test_erase_effect(self):
        self.erase("effect", slug="e1")
        self.assertEqual(self.query("SELECT count(*) FROM work WHERE doi = '10.1234/a'"), [(1,)])   # still an original in FLoRA
        self.assert_gone("Undated note", "wiki/One")


def openalex_record(doi, n, people, cites=()):
    uni = {"id": "https://openalex.org/I1", "display_name": "Uni One", "ror": "https://ror.org/1", "country_code": "DE", "type": "education"}
    level = lambda i, name: {"id": f"https://openalex.org/x/{i}", "display_name": name}  # noqa: E731
    return {"id": f"https://openalex.org/W{n}", "doi": f"https://doi.org/{doi}", "ids": {}, "type": "article", "language": "en", "cited_by_count": 100,
            "open_access": {"oa_status": "green", "oa_url": "https://x.org/1"}, "biblio": {"volume": "99", "first_page": "1", "last_page": "9"},
            "primary_location": {"source": {"id": f"https://openalex.org/S{n}", "display_name": "J Alpha" if n == 1 else "J Beta", "issn_l": f"1111-111{n}", "host_organization_name": "Pub"}},
            "counts_by_year": [{"year": 2025, "cited_by_count": 4}], "referenced_works": [f"https://openalex.org/W{c}" for c in cites],
            "topics": [{"id": "https://openalex.org/T5", "display_name": "Topic", "score": 0.9, "subfield": level(3, "Sub"), "field": level(2, "Field"), "domain": level(1, "Domain")}],
            "authorships": [{"author": {"id": f"https://openalex.org/A{i}", "display_name": name, "orcid": None}, "raw_author_name": name, "institutions": [uni],
                             "affiliations": [{"raw_affiliation_string": f"Lab of {name}, Uni One", "institution_ids": [uni["id"]]}]} for i, name in people]}


class Ingestion(SmallSources):
    """Runs every SmallSources test again on an enriched database, plus the ones below. No test uses the network."""

    def setUp(self):
        super().setUp()
        raw = self.dir / "raw"
        Cache(raw, "openalex").append({
            "10.1234/a": openalex_record("10.1234/a", 1, [(1, "Yara Zed"), (2, "Ann Ames")]),
            "10.1234/c": openalex_record("10.1234/c", 3, [(3, "Cy Cole"), (1, "Yara Zed")], cites=[1, 77]), "10.1234/b": None})
        Cache(raw, "crossref").append({"10.1234/b": {"DOI": "10.1234/b", "type": "journal-article", "volume": "5", "publisher": "Pub B", "container-title": ["J Beta"]}})
        Cache(raw, "ror").append({"https://ror.org/1": {"locations": [{"geonames_details": {"name": "Halle", "country_code": "DE", "country_name": "Germany", "lat": 51.5, "lng": 12.0}}]}})
        Cache(raw, "pageviews").append({"https://en.wikipedia.org/wiki/One": {"2024": 10, "2025": 20}})
        with (self.dir / "notices.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["OriginalPaperDOI", "RetractionDOI", "RetractionDate", "RetractionPubMedID", "RetractionNature"])
            w.writerow(["10.1234/A", "10.1234/notice", "2/3/2020 0:00", "0", "Retraction"])
            w.writerow(["10.1234/c", "10.1234/n1", "1/1/2020 0:00", "0", "Retraction"])
            w.writerow(["10.1234/c", "10.1234/n2", "1/1/2021 0:00", "0", "Reinstatement"])
        self.db = self.build("enriched.db")

    def test_open_metadata_fills_gaps_only(self):
        self.assertEqual(self.query("SELECT doi, volume, oa_status, work_type FROM work WHERE doi IS NOT NULL ORDER BY doi"),
                         [("10.1234/a", "12", "green", "article"), ("10.1234/b", "5", None, "journal-article"), ("10.1234/c", "99", "green", "article")])
        self.assertEqual(self.query("SELECT v.institution_name, v.country_iso2, i.city FROM v_organisation v JOIN institution i USING (organisation_id)"), [("Uni One", "DE", "Halle")])
        self.assertEqual(self.query("SELECT v.name, p.name FROM venue v LEFT JOIN publisher p USING (publisher_id) ORDER BY 1"), [("J Alpha", "Pub"), ("J Beta", "Pub")])
        self.assertEqual(self.query("SELECT count(*) FROM citation"), [(1,)])
        self.assertEqual(self.query("SELECT sum(views) FROM wikipedia_pageview"), [(30,)])

    def test_retraction_dates_and_reinstatement(self):
        self.assertEqual(self.query("SELECT doi, retracted, retraction_date, retraction_doi FROM v_classic_paper WHERE doi IS NOT NULL ORDER BY doi"),
                         [("10.1234/a", 1, "3 February 2020", "10.1234/notice"), ("10.1234/c", 0, None, None)])

    def test_abstracts_are_never_stored(self):
        self.assertNotIn(b"Copyrighted abstract", self.db.read_bytes())

    def test_erased_author_keeps_the_order_and_leaves_the_cache(self):
        self.erase("author", names=["Yara Zed"], orcids=[])
        order = "SELECT w.doi, a.display_name, v.author_position FROM v_authorship v JOIN author a USING (author_id) JOIN work w USING (work_id) ORDER BY 1, author_order"
        expected = [("10.1234/a", "(erased)", "first"), ("10.1234/a", "Ann Ames", "last"), ("10.1234/c", "Cy Cole", "first"), ("10.1234/c", "(erased)", "last")]
        self.assertEqual(self.query(order), expected)
        self.assert_gone("Yara", "Zed")
        self.assertEqual(self.query(order, db=self.dir / "rebuilt.db"), expected)
        self.assertNotIn("Yara", (self.dir / "raw" / "openalex.jsonl").read_text())

    def test_erased_work_leaves_the_cache(self):
        self.erase("work", identifier="10.1234/a")
        self.assertNotIn("10.1234/a", Cache(self.dir / "raw", "openalex").read())

    def test_only_open_sources_can_be_fetched_or_loaded(self):
        for name, entry in REGISTER.items():
            if entry["status"] == "open":
                self.assertTrue(entry["licence"] and entry["attribution"], name)
            else:
                self.assertTrue(entry["note"], name)
                self.assertRaises(NotAllowed, require_open, name)
        self.assertRaises(NotAllowed, require_open, "Unlisted source")

    def test_pageviews_need_a_contact(self):
        with mock.patch.dict("os.environ", clear=True), self.assertRaisesRegex(NotAllowed, "LIGHTHOUSE_CONTACT"):
            fetch("pageviews", self.db, self.dir / "raw", Suppressions())

    def test_fetch_asks_once_and_ignores_other_dois(self):
        asked = []

        def batch(dois):
            asked.extend(dois)
            return [openalex_record("10.1234/x", 1, []), openalex_record("10.9999/other", 2, [])]
        cache = Cache(self.dir / "new", "openalex")
        for _ in range(2):
            fetch_by_doi("Test", ["10.1234/x", "10.1234/y", "10.1234/odd,doi"], batch, cache, Suppressions(), pause=0)
        self.assertEqual(asked, ["10.1234/x", "10.1234/y"])
        self.assertEqual({k: bool(r) for k, r in cache.read().items()}, {"10.1234/x": True, "10.1234/y": False})
        self.assertEqual(plan(self.db, self.dir / "raw", Suppressions())["openalex"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
