"""Build the Lighthouse database (SQLite, 3NF) from the current data.

    python db/build.py [--data data/data.json] [--out data/lighthouse.db]

The current data repeats each paper on every effect it belongs to, so the same
DOI can carry different titles or years in different rows. The loader keeps one
work per DOI (or per title+year when there is no DOI), picks the most common
value, and writes every conflict it resolved to a report instead of hiding it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_flora as load_flora_mod  # noqa: E402
from load_enrichment import Enricher, add_notice, iso_date, load_notices  # noqa: E402
from suppression import SUPPRESSION_PATH, Suppressions, normalise_doi, work_keys  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).resolve().parent / "schema.sql"
# FLoRA and FReD live in sibling repositories; both are optional inputs.
DEFAULT_FLORA_DIR = ROOT.parent / "flora-explorer" / "data"
DEFAULT_FRED = ROOT.parent / "FReD-data" / "output" / "FReD.xlsx"
# The published releases that build_lighthouse_mvp.py downloads: newer, with stable ids. Preferred when present.
RELEASED_FLORA = ROOT / "data" / "raw" / "flora.csv"
RELEASED_FRED = ROOT / "data" / "raw" / "fred.csv"

RELEVANCE = {"effect article": "effect_article", "more general article": "more_general", "non-related": "non_related"}
ROLES = {"foundational", "replication", "reproduction", "critique", "meta_analysis", "commentary", "other"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def most_common(values: list) -> object:
    return Counter(values).most_common(1)[0][0]


def build(data_path: Path, out_path: Path, flora_dir: Path | None = None, fred_path: Path | None = None,
          flora_csv: Path | None = None, suppressions: Suppressions | None = None, raw_dir: Path | None = None,
          notices_csv: Path | None = None) -> dict:
    raw = json.loads(data_path.read_text(encoding="utf-8"))
    effects, papers, wikis = raw["effects"], raw["papers"], raw["wikis"]
    report: dict[str, list] = defaultdict(list)
    suppressions = suppressions or Suppressions()

    def shown(row: dict, id_field: str) -> bool:
        return not suppressions.blocks("effect", [row[id_field]])

    def paper_keys(p: dict) -> list[str]:
        return work_keys(p.get("doi"), p.get("title"), p.get("year"), None)

    effects = [e for e in effects if shown(e, "id")]
    wikis = [w for w in wikis if shown(w, "effect_id")]
    papers = [{**p, "row": i} for i, p in enumerate(papers, start=1)]
    papers = [p for p in papers if shown(p, "effect_id") and not suppressions.blocks("work", paper_keys(p))]
    for p in papers:
        if suppressions.blocks("references", paper_keys(p)):
            p["apa"] = ""

    if out_path.exists():
        out_path.unlink()
    con = sqlite3.connect(out_path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))

    with con:  # one transaction: all or nothing
        # Provenance
        xlsx = ROOT / "FORRT_Lighthouse_Data.xlsx"
        sheet_src = load_flora_mod.add_source(con, "Lighthouse sheet", sha256(xlsx) if xlsx.exists() else sha256(data_path), None)
        rw = ROOT / "data" / "retraction_watch.csv"
        rw_src = load_flora_mod.add_source(con, "Retraction Watch (via Crossref)", sha256(rw) if rw.exists() else None,
                                           "https://gitlab.com/crossref/retraction-watch-data")

        # Taxonomy: field ← discipline ← subdiscipline; clusters per discipline
        field_id, disc_id, sub_id, clus_id = {}, {}, {}, {}
        for e in effects:
            f, d, s = e["field"], e["discipline"], e["sub_discipline"]
            if f not in field_id:
                field_id[f] = con.execute("INSERT INTO research_field (name) VALUES (?)", (f,)).lastrowid
            if d not in disc_id:
                disc_id[d] = con.execute("INSERT INTO discipline (research_field_id, name) VALUES (?,?)", (field_id[f], d)).lastrowid
            if (d, s) not in sub_id:
                sub_id[(d, s)] = con.execute("INSERT INTO subdiscipline (discipline_id, name) VALUES (?,?)", (disc_id[d], s)).lastrowid
            for c in e.get("clusters", []):
                if (d, c) not in clus_id:
                    clus_id[(d, c)] = con.execute("INSERT INTO cluster (discipline_id, name) VALUES (?,?)", (disc_id[d], c)).lastrowid

        # Effects
        effect_id = {}
        for e in effects:
            effect_id[e["id"]] = con.execute(
                "INSERT INTO effect (slug, name, description, subdiscipline_id, curated_status, source_dataset_id) VALUES (?,?,?,?,?,?)",
                (e["id"], e["name"], e.get("description") or None, sub_id[(e["discipline"], e["sub_discipline"])],
                 e.get("status") or "unknown", sheet_src)).lastrowid
            for pos, c in enumerate(dict.fromkeys(e.get("clusters", [])), start=1):   # sheet order; first = primary
                con.execute("INSERT INTO effect_cluster (effect_id, cluster_id, position) VALUES (?,?,?)",
                            (effect_id[e["id"]], clus_id[(e["discipline"], c)], pos))

        # Works: one per DOI, or per (title, year) when the DOI is missing or invalid
        def work_key(p: dict) -> tuple:
            doi = normalise_doi(p.get("doi"))
            return ("doi", doi) if doi else ("title", (p.get("title") or "").strip().lower(), p.get("year"))

        groups: dict[tuple, list[dict]] = defaultdict(list)
        for p in papers:
            groups[work_key(p)].append(p)

        work_id = {}
        for key, rows in groups.items():
            titles = [(r.get("title") or "Untitled").strip() for r in rows]
            years = [r.get("year") for r in rows]
            apas = [r.get("apa") for r in rows if r.get("apa") and r.get("apa") != "nan"]
            title, year = most_common(titles), most_common(years)
            if len({t.lower() for t in titles}) > 1 or len(set(years)) > 1:
                report["work_conflicts"].append({
                    "doi": key[1] if key[0] == "doi" else None,
                    "titles": sorted(set(titles)), "years": sorted({y for y in years if y is not None}),
                    "kept": {"title": title, "year": year},
                })
            if key[0] == "title":
                report["works_without_doi"].append({"title": title, "year": year, "supplied_doi": rows[0].get("doi")})
            work_id[key] = con.execute(
                "INSERT INTO work (doi, title, publication_year, source_dataset_id) VALUES (?,?,?,?)",
                (key[1] if key[0] == "doi" else None, title, year, sheet_src)).lastrowid
            if apas:
                con.execute("INSERT INTO work_reference (work_id, source_dataset_id, format, text) VALUES (?,?,'apa',?)",
                            (work_id[key], sheet_src, most_common(apas)))

            # Retraction facts were repeated on every row; they describe the work, once.
            retracted = [r for r in rows if r.get("retracted")]
            if retracted:
                r = retracted[0]
                add_notice(con, work_id[key], "retraction", iso_date(r.get("retraction_date")), normalise_doi(r.get("retraction_doi")),
                           str(r["retraction_pubmed_id"]) if r.get("retraction_pubmed_id") else None, rw_src)

        # Effect ↔ work links, with role, summary and the curator's order on the link
        next_pos: Counter = Counter()
        sheet_records = []
        for p in papers:
            role = p.get("classification") or "other"
            if role not in ROLES:
                report["unknown_roles"].append({"effect": p["effect_id"], "role": role})
                role = "other"
            try:
                con.execute(
                    "INSERT INTO effect_work (effect_id, work_id, role, summary, position, source_dataset_id) VALUES (?,?,?,?,?,?)",
                    (effect_id[p["effect_id"]], work_id[work_key(p)], role, p.get("summary") or None,
                     next_pos[p["effect_id"]] + 1, sheet_src))
                next_pos[p["effect_id"]] += 1
            except sqlite3.IntegrityError:
                # Same effect, work and role listed twice. The first summary is kept; if the
                # summaries differ, both are reported, as the rows may be different papers
                # sharing a wrongly entered DOI. The sheet's curators have to decide.
                kept = con.execute("SELECT summary FROM effect_work WHERE effect_id=? AND work_id=? AND role=?",
                                   (effect_id[p["effect_id"]], work_id[work_key(p)], role)).fetchone()[0] or ""
                entry = {"effect": p["effect_id"], "doi": normalise_doi(p.get("doi")), "role": role}
                report["duplicate_links"].append(entry)
                if (p.get("summary") or "").strip() != kept.strip():
                    report["summary_conflicts"].append({**entry, "kept": kept, "dropped": p.get("summary") or ""})
            record = load_flora_mod.add_record(con, sheet_src, f"papers_review {p['row']}")
            con.execute("INSERT INTO effect_work_source (source_record_id, effect_id, work_id, role) VALUES (?,?,?,?)",
                        (record, effect_id[p["effect_id"]], work_id[work_key(p)], role))
            sheet_records.append((record, p, role))

        # Wikipedia: one article per URL; relevance belongs to the effect ↔ article link
        art_rows: dict[str, list[dict]] = defaultdict(list)
        for w in wikis:
            # Rows with no URL are placeholders, not articles; report them instead of storing them.
            if not (w.get("url") or "").strip():
                report["wikipedia_without_url"].append({"effect": w["effect_id"], "validation": w.get("validation")})
                cells = {k: w.get(k) or None for k in ("effect_id", "title", "year", "validation", "pageid")}
                load_flora_mod.store_leftovers(con, load_flora_mod.add_record(con, sheet_src, f"effects_wikipedia {w['effect_id']}"), cells, {})
                continue
            art_rows[w["url"]].append(w)
        art_id = {}
        for url, rows in art_rows.items():
            titles, years = [r["title"] for r in rows], [r.get("year") for r in rows]
            if len(set(titles)) > 1 or len(set(years)) > 1:
                report["wikipedia_conflicts"].append({"url": url, "titles": sorted(set(titles)), "years": sorted({y for y in years if y})})
            art_id[url] = con.execute(
                "INSERT INTO wikipedia_article (url, page_id, title, created_year) VALUES (?,?,?,?)",
                (url, most_common([r.get("pageid") for r in rows]), most_common(titles), most_common(years))).lastrowid
        wiki_pos: Counter = Counter()
        for w in wikis:
            if w["url"] not in art_id:
                continue
            rel = RELEVANCE.get((w.get("validation") or "").strip().lower())
            if rel is None:
                report["unknown_wikipedia_relevance"].append({"effect": w["effect_id"], "url": w["url"], "validation": w.get("validation")})
                continue
            try:
                con.execute("INSERT INTO effect_wikipedia (effect_id, wikipedia_article_id, relevance, position) VALUES (?,?,?,?)",
                            (effect_id[w["effect_id"]], art_id[w["url"]], rel, wiki_pos[w["effect_id"]] + 1))
                wiki_pos[w["effect_id"]] += 1
            except sqlite3.IntegrityError:
                report["duplicate_wikipedia_links"].append({"effect": w["effect_id"], "url": w["url"]})

    # FLoRA and FReD: optional, loaded when their files are available.
    fit = None
    sources = {}
    if flora_dir and (flora_dir / "outcome_vocabulary.json").exists() and (flora_csv or flora_dir / "flora.csv").exists():
        meta = {}
        if flora_csv is None:
            flora_csv, meta_path = flora_dir / "flora.csv", flora_dir / "flora_meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        with con:
            alias, missing = load_flora_mod.load_vocabulary(con, flora_dir / "outcome_vocabulary.json")
            sources["FLoRA rows"] = load_flora_mod.load_flora(
                con, load_flora_mod.read_rows(flora_csv, missing), meta.get("last_updated") or sha256(flora_csv),
                meta.get("source_url"), alias, report, suppressions)
            if fred_path and fred_path.exists():
                sources["FReD rows"] = load_flora_mod.load_fred(
                    con, load_flora_mod.read_rows(fred_path, missing), sha256(fred_path), alias, report, suppressions)
        fit = load_flora_mod.cross_check(con)

    with con:
        if notices_csv and notices_csv.exists():
            sources["Integrity notices"] = load_notices(con, notices_csv, rw_src)
        if raw_dir:
            sources.update(Enricher(con, raw_dir, suppressions, report).load())

    # Last, because FLoRA and FReD can replace a sheet title or year.
    with con:
        for record, p, role in sheet_records:
            doi, title, year, apa, summary = con.execute(
                "SELECT doi, title, year, apa, summary FROM v_classic_paper WHERE effect_id = ? AND classification = ? AND sort_position = "
                "(SELECT position FROM effect_work WHERE effect_id = ? AND work_id = ? AND role = ?)",
                (p["effect_id"], role, effect_id[p["effect_id"]], work_id[work_key(p)], role)).fetchone()
            cells = {k: p.get(k) or None for k in ("doi", "title", "year", "apa", "summary")}
            load_flora_mod.store_leftovers(con, record, cells, {
                "doi": bool(doi) and normalise_doi(p.get("doi")) == doi, "title": title, "year": year, "apa": apa, "summary": summary})
        con.execute("DELETE FROM venue WHERE venue_id NOT IN (SELECT venue_id FROM work WHERE venue_id IS NOT NULL)")

    counts = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in (
        "research_field", "discipline", "subdiscipline", "cluster", "effect", "effect_cluster",
        "work", "effect_work", "integrity_notice", "wikipedia_article", "effect_wikipedia",
        "replication_link", "replication_outcome", "claim", "claim_replication", "claim_replication_estimate", "estimate",
        "keyword", "author", "authorship", "institution", "raw_affiliation", "work_topic", "work_citation_count", "citation",
        "wikipedia_pageview", "work_practice", "byline_author", "work_reference", "venue", "source_record", "source_value")}
    con.execute("PRAGMA optimize")
    con.close()
    return {"counts": counts, "input": {"effects": len(effects), "papers": len(papers), "wikis": len(wikis), **sources},
            "report": report, "fit": fit}


def write_report(result: dict, path: Path) -> None:
    r = result["report"]
    lines = ["# Database build report", "", f"Built {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
             "## Rows", "", "| Table | Rows |", "|---|---|"]
    lines += [f"| {t} | {n:,} |" for t, n in result["counts"].items()]
    lines += ["", "## Data quality", "",
              f"- **{len(r['work_conflicts'])} works** had conflicting titles or years across the sheet's rows. "
              "The most common value was kept; all variants are listed below.",
              f"- **{len(r['works_without_doi'])} works** have no valid DOI and are identified by title and year.",
              f"- **{len(r['duplicate_links'])}** duplicate effect–paper rows and **{len(r['duplicate_wikipedia_links'])}** "
              "duplicate effect–Wikipedia rows were merged.",
              f"- **{len(r['summary_conflicts'])}** of those duplicates had a *different* summary. They may be different papers "
              "sharing a wrongly entered DOI; each is listed below for the curators.",
              f"- **{len(r['wikipedia_conflicts'])} Wikipedia articles** had conflicting titles or years.",
              f"- **{len(r['wikipedia_without_url'])} Wikipedia rows** had no URL and were skipped"
              + (f"; {sum(1 for x in r['wikipedia_without_url'] if x['validation'] != 'non-related')} of them are marked as relevant: "
                 + ", ".join(x['effect'] for x in r['wikipedia_without_url'] if x['validation'] != 'non-related')
                 if any(x['validation'] != 'non-related' for x in r['wikipedia_without_url']) else "") + ".", ""]
    if r["work_conflicts"]:
        lines += ["## Works with conflicting titles or years", "", "| DOI | Titles in the sheet | Years | Kept |", "|---|---|---|---|"]
        for c in r["work_conflicts"]:
            ts = "<br>".join(t.replace("|", "\\|") for t in c["titles"])
            lines.append(f"| {c['doi'] or '(no DOI)'} | {ts} | {', '.join(map(str, c['years']))} | "
                         f"{c['kept']['title'].replace('|', '/')} ({c['kept']['year']}) |")
    if r["summary_conflicts"]:
        lines += ["", "## Duplicate rows with different summaries (needs curator review)", "",
                  "| Effect | DOI | Role | Kept summary | Other summary |", "|---|---|---|---|---|"]
        def cut(t: str) -> str:
            t = t if len(t) <= 160 else t[:160] + "…"
            return t.replace("|", "/").replace("\n", " ")
        lines += [f"| {c['effect']} | {c['doi'] or '(no DOI)'} | {c['role']} | {cut(c['kept'])} | {cut(c['dropped'])} |" for c in r["summary_conflicts"]]
    fit = result.get("fit")
    if fit:
        def doi(d): return d or "(no DOI)"
        replaced = r["titles_replaced"]
        wrong_doi = [x for x in replaced if x["kind"].startswith("different paper")]
        kinds = Counter(x["kind"] for x in replaced)
        lines += ["", "## FLoRA and FReD", "",
                  f"Loaded {result['input'].get('FLoRA rows', 0):,} FLoRA rows and {result['input'].get('FReD rows', 0):,} FReD rows "
                  f"into the same database: {fit['works_total']:,} works, {fit['pairs_total']:,} replication pairs, "
                  f"{fit['claims']:,} findings and {fit['estimates']:,} estimates.", "",
                  "### How the sources fit", "",
                  f"- **{fit['effects_whose_foundational_paper_has_replications']} of {fit['effects_total']} Lighthouse effects** have a "
                  "foundational paper with replication evidence in FLoRA.",
                  f"- **{fit['lighthouse_works_in_replication_pairs']} of {fit['lighthouse_works']:,} Lighthouse papers** appear in a replication pair.",
                  f"- Lighthouse names **{fit['lighthouse_replication_claims']}** original → replication pairs; "
                  f"**{fit['lighthouse_replication_claims_confirmed_by_flora']}** are in FLoRA, "
                  f"**{len(fit['lighthouse_pairs_missing_from_flora'])}** are not (listed below: candidates for FLoRA, or Lighthouse errors).",
                  f"- Papers Lighthouse calls foundational that FLoRA knows only as replications: **{len(fit['role_conflicts'])}**.",
                  "- FLoRA's pair verdict against FReD's finding verdicts: "
                  + "; ".join(f"{k}: **{v}**" for k, v in fit["flora_vs_fred_verdicts"].items()) + ".",
                  f"- **{len(replaced)} titles or years** were improved by merging sources: "
                  f"{kinds['label replaced by title']} author–year labels and {kinds['reference text replaced by title']} pasted references "
                  f"replaced by the real title, {kinds['more complete title']} truncated titles completed, "
                  f"{kinds['same paper, wording corrected']} wordings or spellings corrected, {kinds['garbled title repaired']} garbled title repaired, "
                  f"{sum(1 for x in replaced if x.get('year_changed'))} years corrected "
                  f"({kinds['year']} on their own, the rest together with the title). **{len(wrong_doi)} sheet titles name a different paper than their DOI**, "
                  "which suggests a wrong DOI in the sheet (listed below).",
                  f"- FReD pairs not in FLoRA: **{len(r['fred_pairs_not_in_flora'])}** (the two releases can differ in age). "
                  f"Duplicate FLoRA pairs: **{len(r['flora_duplicate_pairs'])}**. Unidentifiable FReD rows: **{len(r['fred_unidentifiable'])}**.",
                  f"- Outcome values not in FLoRA's vocabulary, stored as 'unrecognised' with the raw value kept: **{len(r['flora_unmapped_outcomes']) + len(r['fred_unmapped_outcomes'])}**. "
                  f"Unreadable p-value comparators: **{len(r['fred_unmapped_p_comparators'])}** "
                  + (f"({', '.join(sorted({x['value'] for x in r['fred_unmapped_p_comparators']}))})" if r['fred_unmapped_p_comparators'] else "") + ".",
                  f"- Remaining title or year disagreements between FLoRA and FReD: **{len(r['cross_source_conflicts'])}**.", ""]
        if wrong_doi:
            lines += ["### Sheet titles that do not match their DOI (check the DOI in the sheet)", "",
                      "| DOI | Title in the Lighthouse sheet | Title for that DOI |", "|---|---|---|"]
            lines += [f"| {doi(x['doi'])} | {x['was'].replace('|', '/')} | {x['now'].replace('|', '/')} ({x['now_source']}) |" for x in wrong_doi]
        if fit["lighthouse_pairs_missing_from_flora"]:
            lines += ["", "### Lighthouse replication pairs not in FLoRA", "", "| Effect | Original DOI | Replication DOI |", "|---|---|---|"]
            lines += [f"| {x['effect']} | {doi(x['original'])} | {doi(x['replication'])} |" for x in fit["lighthouse_pairs_missing_from_flora"]]
        if fit["verdict_disagreements"]:
            lines += ["", "### FLoRA pair verdicts that FReD's finding verdicts contradict", "",
                      "| Original | Replication | FLoRA (pair) | FReD (findings) |", "|---|---|---|---|"]
            lines += [f"| {doi(x['original'])} | {doi(x['replication'])} | {x['flora_pair']} | {', '.join(x['fred_findings'])} |" for x in fit["verdict_disagreements"]]
    if r["works_without_doi"]:
        lines += ["", "## Works without a valid DOI", "", "| Title | Year | DOI field in the sheet |", "|---|---|---|"]
        lines += [f"| {w['title'].replace('|', '/')} | {w['year']} | {w['supplied_doi'] or '(empty)'} |" for w in r["works_without_doi"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "data.json")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "lighthouse.db")
    ap.add_argument("--report", type=Path, default=ROOT / "data" / "db_build_report.md")
    ap.add_argument("--flora-dir", type=Path, default=DEFAULT_FLORA_DIR, help="folder with flora.csv, outcome_vocabulary.json, flora_meta.json")
    ap.add_argument("--flora", type=Path, default=RELEASED_FLORA if RELEASED_FLORA.exists() else None, help="flora.csv, when not the one in --flora-dir")
    ap.add_argument("--fred", type=Path, default=RELEASED_FRED if RELEASED_FRED.exists() else DEFAULT_FRED, help="fred.csv or FReD.xlsx")
    ap.add_argument("--suppressions", type=Path, default=SUPPRESSION_PATH, help="erased entries that must not be imported again")
    ap.add_argument("--lighthouse-only", action="store_true", help="skip FLoRA and FReD")
    args = ap.parse_args()
    result = build(args.data, args.out, None if args.lighthouse_only else args.flora_dir, args.fred, args.flora,
                   Suppressions(args.suppressions), None if args.lighthouse_only else ROOT / "data" / "raw", ROOT / "data" / "retraction_watch.csv")
    write_report(result, args.report)
    print(f"Built {args.out} from {args.data}")
    for t, n in result["counts"].items():
        print(f"  {t:<20} {n:>6,}")
    r = result["report"]
    print(f"Resolved {len(r['work_conflicts'])} work conflicts; {len(r['works_without_doi'])} works without DOI. "
          f"Details: {args.report}")
    if result["fit"] is None:
        print("FLoRA/FReD not loaded (files not found, or --lighthouse-only).")


if __name__ == "__main__":
    main()
