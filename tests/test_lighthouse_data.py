import json
import tempfile
import unittest
from pathlib import Path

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
                conn.execute("INSERT INTO works(work_id,doi,title,metadata_status) VALUES(?,?,?,?)", ("w1", "10.1/a", "Original", "test"))
                conn.execute("INSERT INTO works(work_id,doi,title,metadata_status) VALUES(?,?,?,?)", ("w2", "10.1/b", "Replication", "test"))
                conn.execute("INSERT INTO persons VALUES(?,?,?,?,?,?)", ("A1", "A1", None, "Ada Author", "openalex-id", 1.0))
                conn.execute("INSERT INTO organizations VALUES(?,?,?,?,?,?,?,?)", ("I1", "I1", None, "Example University", "NL", "education", "openalex-id", 1.0))
                conn.execute("INSERT INTO authorships VALUES(?,?,?,?,?)", ("w1", "A1", 1, 1, json.dumps([])))
                conn.execute("INSERT INTO affiliations VALUES(?,?,?,?,?)", ("w1", "A1", "I1", "openalex", 1.0))
                conn.execute("INSERT INTO relationships VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", ("FLORA-1", "w1", "w2", "replication", "success", None, None, None, None, None, "manual", "flora"))
            conn.close()

            store = LighthouseStore(db)
            self.assertEqual(store.work("10.1/a")["denominator"], 1)
            self.assertEqual(store.person("A1")["denominator"], 1)
            self.assertEqual(store.organization("I1")["denominator"], 1)


if __name__ == "__main__":
    unittest.main()
