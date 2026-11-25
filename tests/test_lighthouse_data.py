import json
import tempfile
import unittest
from pathlib import Path

from build_lighthouse_mvp import import_fred, upsert_source
from lighthouse_data import LighthouseStore, init_db, normalize_doi


class LighthouseDataTests(unittest.TestCase):
    def test_normalize_doi(self):
        self.assertEqual(normalize_doi("https://doi.org/10.1000/ABC"), "10.1000/abc")
        self.assertIsNone(normalize_doi("not a doi"))

    def test_multilevel_dossiers(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "test.sqlite"
            with init_db(db) as conn:
                conn.execute("INSERT INTO sources VALUES(?,?,?,?,?)", ("flora", "FLoRA", "u", "CC BY 4.0", "t"))
                conn.execute("INSERT INTO sources VALUES(?,?,?,?,?)", ("openalex", "OpenAlex", "u", "CC0", "t"))
                conn.execute("INSERT INTO sources VALUES(?,?,?,?,?)", ("fred", "FReD", "u", "CC BY 4.0", "t"))
                conn.execute("INSERT INTO works(work_id,doi,title,metadata_status) VALUES(?,?,?,?)", ("w1", "10.1/a", "Original", "test"))
                conn.execute("INSERT INTO works(work_id,doi,title,metadata_status) VALUES(?,?,?,?)", ("w2", "10.1/b", "Replication", "test"))
                conn.execute("INSERT INTO persons VALUES(?,?,?,?,?,?)", ("A1", "A1", None, "Ada Author", "openalex-id", 1.0))
                conn.execute("INSERT INTO organizations VALUES(?,?,?,?,?,?,?,?)", ("I1", "I1", None, "Example University", "NL", "education", "openalex-id", 1.0))
                conn.execute("INSERT INTO authorships VALUES(?,?,?,?,?)", ("w1", "A1", 1, 1, json.dumps([])))
                conn.execute("INSERT INTO affiliations VALUES(?,?,?,?,?)", ("w1", "A1", "I1", "openalex", 1.0))
                conn.execute("INSERT INTO relationships VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", ("FLORA-1", "w1", "w2", "replication", "success", None, None, None, None, None, "manual", "flora"))
                conn.execute("""INSERT INTO effect_records(
                    effect_uid,original_work_id,report_work_id,original_doi,report_doi,
                    description,reported_success,source_id) VALUES(?,?,?,?,?,?,?,?)""",
                    ("fe00001", "w1", "w2", "10.1/a", "10.1/b", "A testable effect", "success", "fred"))
            conn.close()

            store = LighthouseStore(db)
            self.assertEqual(store.work("10.1/a")["denominator"], 1)
            self.assertEqual(store.work("10.1/a")["denominators"]["fred_effects"], 1)
            self.assertEqual(store.work("10.1/a")["effects"][0]["effect_uid"], "fe00001")
            self.assertEqual(store.person("A1")["denominator"], 1)
            self.assertEqual(store.person("A1")["denominators"]["fred_effects"], 1)
            self.assertEqual(store.organization("I1")["denominator"], 1)

    def test_fred_effect_uid_and_doi_links_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "fred.sqlite"
            with init_db(db) as conn:
                upsert_source(conn, "fred", "FReD", "u", "CC BY 4.0", "t")
                rows = [{
                    "effect_uid": "fe01188",
                    "doi_o": "https://doi.org/10.1037/0003-066X.54.6.408",
                    "doi_r": "10.31234/osf.io/mtsx8",
                    "title_o": "Original",
                    "title_r": "Replication",
                    "description": "A source-described effect",
                    "reported_success": "failed",
                }]
                dois = import_fred(conn, rows, "t", 0)
                effect = conn.execute(
                    "SELECT effect_uid, original_doi, report_doi, reported_success FROM effect_records"
                ).fetchone()
                self.assertEqual(effect[0], "fe01188")
                self.assertEqual(effect[1], "10.1037/0003-066x.54.6.408")
                self.assertEqual(effect[2], "10.31234/osf.io/mtsx8")
                self.assertEqual(effect[3], "failed")
                self.assertEqual(dois, {"10.1037/0003-066x.54.6.408", "10.31234/osf.io/mtsx8"})
            conn.close()


if __name__ == "__main__":
    unittest.main()
