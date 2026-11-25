"""Export the distinct FLoRA/FReD DOI universe for Altmetric Explorer.

The text file is formatted for Explorer's identifier paste box.  The CSV keeps
source-membership flags so a downloaded Altmetric export can be audited and
joined back to Lighthouse later.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=Path("data/lighthouse_mvp.sqlite"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/exports"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.database) as connection:
        rows = connection.execute(
            """
            WITH doi_sources AS (
                SELECT lower(w.doi) AS doi, 'FLoRA' AS source
                FROM relationships r JOIN works w ON w.work_id = r.original_work_id
                WHERE w.doi IS NOT NULL
                UNION ALL
                SELECT lower(w.doi), 'FLoRA'
                FROM relationships r JOIN works w ON w.work_id = r.report_work_id
                WHERE w.doi IS NOT NULL
                UNION ALL
                SELECT lower(original_doi), 'FReD' FROM effect_records
                WHERE original_doi IS NOT NULL
                UNION ALL
                SELECT lower(report_doi), 'FReD' FROM effect_records
                WHERE report_doi IS NOT NULL
            )
            SELECT doi,
                   max(source = 'FLoRA') AS in_flora,
                   max(source = 'FReD') AS in_fred
            FROM doi_sources
            WHERE doi LIKE '10.%/%'
            GROUP BY doi
            ORDER BY doi
            """
        ).fetchall()

    identifiers_path = args.output_dir / "altmetric_identifiers.txt"
    identifiers_path.write_text("\n".join(row[0] for row in rows) + "\n", encoding="utf-8")

    manifest_path = args.output_dir / "altmetric_identifier_manifest.csv"
    with manifest_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["doi", "in_flora", "in_fred"])
        writer.writerows(rows)

    print(f"Exported {len(rows)} distinct DOIs")
    print(identifiers_path.resolve())
    print(manifest_path.resolve())


if __name__ == "__main__":
    main()
