import csv
import tempfile
import unittest
from pathlib import Path

from app import build_dashboard_summary, create_app
from lighthouse_data import init_db


class FakeLighthouseStore:
    def overview(self):
        return {"works": 12, "relationships": 3, "effects": 2, "observatory_records": 8,
                "persons": 4, "organizations": 2}


class DashboardTests(unittest.TestCase):
    def test_altmetric_summary_is_derived_from_export(self):
        with tempfile.TemporaryDirectory() as directory:
            export = Path(directory) / "altmetric.csv"
            fields = ["Altmetric Attention Score", "Title", "DOI", "Journal/Collection Title",
                      "News mentions", "Blog mentions", "Policy mentions", "Patent mentions",
                      "Wikipedia mentions", "Peer review mentions", "X mentions", "Bluesky mentions",
                      "Reddit mentions"]
            with export.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow({"Altmetric Attention Score": "9", "Title": "First", "DOI": "10.1/a",
                                 "News mentions": "2", "X mentions": "7"})
                writer.writerow({"Altmetric Attention Score": "0", "Title": "Second", "DOI": "10.1/b",
                                 "News mentions": "1", "X mentions": "0"})
            summary = build_dashboard_summary(FakeLighthouseStore(), export)
            self.assertEqual(summary["portfolio"]["works"], 12)
            self.assertEqual(summary["altmetric"]["tracked_outputs"], 2)
            self.assertEqual(summary["altmetric"]["outputs_with_attention"], 1)
            self.assertEqual(summary["altmetric"]["source_totals"]["News"], 3)
            self.assertEqual(summary["altmetric"]["top_outputs"][0]["title"], "First")

    def test_missing_altmetric_export_is_explicit(self):
        summary = build_dashboard_summary(FakeLighthouseStore(), Path("missing-export.csv"))
        self.assertFalse(summary["altmetric"]["available"])
        self.assertEqual(summary["altmetric"]["tracked_outputs"], 0)

    def test_home_dashboard_and_explorer_are_separate_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "lighthouse.sqlite"
            init_db(db).close()
            app = create_app(Path(directory) / "missing.json", db, Path(directory) / "issues.jsonl")
            app.testing = True
            client = app.test_client()
            home = client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b'href="/dashboard"', home.data)
            self.assertNotIn(b"simulated data", home.data)
            dashboard = client.get("/dashboard")
            self.assertEqual(dashboard.status_code, 200)
            self.assertIn(b"From one claim to the research system around it", dashboard.data)
            self.assertIn(b"Illustrative / simulated data", dashboard.data)
            self.assertEqual(client.get("/explore").status_code, 200)


if __name__ == "__main__":
    unittest.main()
