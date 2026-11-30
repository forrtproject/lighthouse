"""Load FLoRA (reference pairs) and FReD (findings and effect sizes) into the database.

Used by db/build.py. Both sources are optional: when their files are absent
(e.g. on the Render build, which only has this repository) the build loads
Lighthouse alone.

Inputs
  FLoRA  flora.csv + outcome_vocabulary.json (daily snapshot in flora-explorer/data,
         copied from FReD-data's main branch; provenance in flora_meta.json)
  FReD   FReD.xlsx from FReD-data/output

What is deliberately not stored
  FLoRA's generic `outcome` column joins the per-dimension verdicts into one
  string ("computationally reproducible, robust"). It is derived from the
  dimension columns, so storing it would break 3NF; the dimensions are stored.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
DIMENSION_COLUMNS = {
    # dimension: (verdict column, quote column, quote-source column)
    "replication": ("outcome_replication", "outcome_replication_quote", "out_quote_replication_source"),
    "computational": ("outcome_computation", "outcome_computational_quote", "out_quote_computational_source"),
    "robustness": ("outcome_robustness", "outcome_robustness_quote", "out_quote_robust_source"),
}
P_COMPARATOR = {"l (<)": "<", "<": "<", "e (=)": "=", '"="': "=", "=": "=", "g (>)": ">", ">": ">",
                "ge (>=)": ">=", "le (<=)": "<=", "<=": "<=", ">=": ">="}
STANDARDISED = {"d": 1, "g": 1, "r": 1, "etasq": 1, "etasq (partial)": 1, "beta (std)": 1, "r-squared": 1, "or": 0,
                "b (unstd)": 0, "test statistic": 0}


def normalise_doi(value: object) -> str | None:
    s = str(value or "").strip()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s, flags=re.I).strip().lower()
    return s if DOI_RE.match(s) else None


def clean(value: object, missing: set[str]) -> str | None:
    """Text value, or None for empty, NaN and FLoRA's missing markers."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    s = str(value).strip()
    return None if s.lower() in missing else s


def to_int(value: object) -> int | None:
    try:
        f = float(str(value).strip())
        return int(f) if f.is_integer() and f > 0 else None
    except (TypeError, ValueError):
        return None


def to_float(value: object) -> float | None:
    try:
        f = float(str(value).strip())
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def file_version(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


# Which source is trusted for bibliographic fields (title, year, venue), highest last.
# The Lighthouse sheet's "title" is often a curator's label ("Evans et al. 2020");
# FLoRA carries the real title. Crossref and OpenAlex will rank above both.
SOURCE_RANK = {"Lighthouse sheet": 0, "FReD": 1, "FLoRA": 2}


def title_core(t: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def looks_like_label(t: str) -> bool:
    """A curator's author–year label rather than a title: 'Pashler 2021', 'Johnson et al. (2014)',
    'Shariff, A. F., & Norenzayan, A. (2007)', 'Calin-Jageman and Caldwell 2014'."""
    t = re.sub(r"\s+", " ", t.replace(" ", " ")).strip(" ‘’'\"")      # sheet cells carry odd spaces and quotes
    t = re.sub(r"\s*\((19|20)\d\d\)\s*$", lambda m: f" {m.group(0).strip('() ')}", t)
    if re.fullmatch(r"[A-Z][\w'’\-]+(,? (and|&) [A-Z][\w'’\-]+)? et al\.?", t):   # 'Johnson et al.' (year kept elsewhere)
        return True
    if not re.search(r"\b(19|20)\d\d[a-z]?\.?$", t) or len(t.split()) > 9:   # otherwise, labels end with the year
        return False
    return bool(re.search(r"\bet al\b|&|\band\b|^[A-Z][\w'’\-]+,? (19|20)\d\d$|^[A-Z][\w'’\-]+, [A-Z]\.", t))


def garbled(t: str) -> bool:
    """A phrase repeated back to back ('…a majority of one against a unanimous majority of one against…')."""
    return bool(re.search(r"(.{20,})\1", title_core(t)))


def merge_titles(current: str, incoming: str, incoming_ranks_higher: bool) -> tuple[str, str] | None:
    """Decide which title to keep when two sources disagree. Returns (title to keep, reason), or None to keep current."""
    c0, c1 = title_core(current), title_core(incoming)
    if c0 == c1:
        return None                                             # formatting only
    if c0.startswith(c1) or c1.startswith(c0):                  # one is a truncation of the other
        longer, shorter = (current, incoming) if len(c0) > len(c1) else (incoming, current)
        keep = shorter if garbled(longer) else longer
        return None if keep == current else (keep, "more complete title" if keep == longer else "garbled title repaired")
    if c1 in c0 and incoming_ranks_higher:                      # current is a full reference containing the title
        return incoming, "reference text replaced by title"
    if c0 in c1:                                                # current is a fragment of the fuller title
        return incoming, "more complete title"
    if looks_like_label(current) and incoming_ranks_higher:
        return incoming, "label replaced by title"
    # Same paper written differently (word order, 'and' vs ',', a misspelling): compare
    # the shorter title with the start of the longer one.
    short, long_ = sorted((c0, c1), key=len)
    if difflib.SequenceMatcher(None, short, long_[:len(short) + 5]).ratio() >= 0.8:
        if incoming_ranks_higher:
            return incoming, "same paper, wording corrected"
        return None
    if incoming_ranks_higher:
        return incoming, "different paper: check the DOI"
    return None


class Works:
    """Find or create works across sources: by DOI, else by title and year, else by URL.

    When sources disagree on a work's title or year, the higher-ranked source
    (SOURCE_RANK) wins and the replaced value is recorded in the report; a
    lower-ranked source never overwrites a higher one.
    """

    def __init__(self, con: sqlite3.Connection, report: dict):
        self.con, self.report = con, report
        self._seen_conflicts: set = set()
        self.venues: dict[str, int] = {n.lower(): i for i, n in con.execute("SELECT venue_id, name FROM venue")}

    def venue(self, name: str | None) -> int | None:
        if not name:
            return None
        key = name.strip().lower()
        if key not in self.venues:
            self.venues[key] = self.con.execute("INSERT INTO venue (name) VALUES (?)", (name.strip(),)).lastrowid
        return self.venues[key]

    def get(self, *, doi, title, year, journal, url, source_id, source_name) -> int | None:
        doi, title = normalise_doi(doi), (title or "").strip()
        year = to_int(year)
        row = None
        if doi:
            row = self.con.execute("SELECT work_id, title, publication_year FROM work WHERE doi = ?", (doi,)).fetchone()
        elif title:
            row = self.con.execute("SELECT work_id, title, publication_year FROM work WHERE doi IS NULL AND lower(title) = lower(?) "
                                   "AND publication_year IS ?", (title, year)).fetchone()
        elif url:
            row = self.con.execute("SELECT work_id, title, publication_year FROM work WHERE url = ?", (url,)).fetchone()
        if row:
            wid, t0, y0 = row
            if (title and title_core(t0) != title_core(title)) or (year and y0 and year != y0):
                current = self.con.execute("SELECT s.name FROM work w LEFT JOIN source_dataset s USING (source_dataset_id) "
                                           "WHERE w.work_id = ?", (wid,)).fetchone()[0]
                higher = SOURCE_RANK.get(source_name, -1) > SOURCE_RANK.get(current, -1)
                decision = merge_titles(t0, title, higher) if title else None
                new_year = year if (higher and year and year != y0) else y0
                if decision or new_year != y0:
                    keep, reason = decision or (t0, "year")
                    self.con.execute("UPDATE work SET title = ?, publication_year = ?, venue_id = coalesce(venue_id, ?), "
                                     "source_dataset_id = CASE WHEN ? THEN ? ELSE source_dataset_id END WHERE work_id = ?",
                                     (keep, new_year, self.venue(journal), int(higher), source_id, wid))
                    self.report["titles_replaced"].append(
                        {"doi": doi, "was": f"{t0} ({y0})", "now": f"{keep} ({new_year})", "was_source": current,
                         "now_source": source_name, "kind": reason, "year_changed": new_year != y0})
                elif (doi, title) not in self._seen_conflicts and title_core(t0) != title_core(title):
                    self._seen_conflicts.add((doi, title))
                    self.report["cross_source_conflicts"].append(
                        {"doi": doi, "kept": f"{t0} ({y0})", "other": f"{title} ({year})", "other_source": source_name})
            if url:
                self.con.execute("UPDATE work SET url = coalesce(url, ?) WHERE work_id = ?", (url, wid))
            return wid
        if not (doi or title or url):
            return None
        return self.con.execute(
            "INSERT INTO work (doi, title, publication_year, venue_id, url, source_dataset_id) VALUES (?,?,?,?,?,?)",
            (doi, title or url, year, self.venue(journal), url, source_id)).lastrowid

    def byline(self, work_id: int, source_id: int, text: str | None) -> None:
        if text:
            self.con.execute("INSERT OR IGNORE INTO work_byline (work_id, source_dataset_id, byline) VALUES (?,?,?)",
                             (work_id, source_id, text))


def load_vocabulary(con: sqlite3.Connection, vocab_path: Path) -> tuple[dict, set[str]]:
    """Outcome categories and aliases from FLoRA's vocabulary file. Returns (alias map, missing markers)."""
    vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
    alias: dict[tuple[str, str], str] = {}
    for dim in DIMENSION_COLUMNS:
        con.execute("INSERT OR IGNORE INTO outcome_dimension (dimension) VALUES (?)", (dim,))
        for item in vocab.get(dim, []):
            con.execute("INSERT INTO outcome_category (dimension, code, label, definition, assessed) VALUES (?,?,?,?,?)",
                        (dim, item["key"], item["label"], item.get("definition"), int(bool(item.get("assessed")))))
            for a in {item["key"], item["label"], *item.get("aliases", [])}:
                a = a.strip().lower()
                if (dim, a) not in alias:
                    alias[(dim, a)] = item["key"]
                    con.execute("INSERT INTO outcome_alias (dimension, alias, code) VALUES (?,?,?)", (dim, a, item["key"]))
    missing = {m.lower() for m in vocab.get("missing_markers", [])} | {""}
    return alias, missing


def load_flora(con, csv_path: Path, meta_path: Path | None, alias: dict, missing: set[str], report: dict) -> int:
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path and meta_path.exists() else {}
    src = con.execute(
        "INSERT INTO source_dataset (name, version, url, licence, retrieved_at) VALUES (?,?,?,?,?)",
        ("FLoRA", meta.get("last_updated") or file_version(csv_path), meta.get("source_url"), None,
         datetime.now(timezone.utc).isoformat(timespec="seconds"))).lastrowid
    works = Works(con, report)
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for i, r in enumerate(rows, start=1):
        v = {k: clean(x, missing) for k, x in r.items()}
        o = works.get(doi=v["doi_o"], title=v["title_o"], year=v["year_o"], journal=v["journal_o"], url=None, source_id=src, source_name="FLoRA")
        rw = works.get(doi=v["doi_r"], title=v["title_r"], year=v["year_r"], journal=v["journal_r"], url=v["url_r"], source_id=src, source_name="FLoRA")
        if o is None or rw is None:
            report["flora_unidentifiable"].append({"row": i}); continue
        if o == rw:
            report["flora_self_pairs"].append({"row": i, "doi": normalise_doi(v["doi_o"])}); continue
        works.byline(o, src, v["author_o"]); works.byline(rw, src, v["author_r"])
        kind = (v["type"] or "").lower()
        if kind not in ("replication", "reproduction"):
            report["flora_unknown_type"].append({"row": i, "type": v["type"]}); continue
        try:
            link = con.execute(
                "INSERT INTO replication_link (original_work_id, replicating_work_id, kind, source_dataset_id, source_record_ref) VALUES (?,?,?,?,?)",
                (o, rw, kind, src, f"row {i}")).lastrowid
        except sqlite3.IntegrityError:
            report["flora_duplicate_pairs"].append({"row": i, "doi_o": normalise_doi(v["doi_o"]), "doi_r": normalise_doi(v["doi_r"])}); continue
        for dim, (vc, qc, sc) in DIMENSION_COLUMNS.items():
            raw = v.get(vc)
            if raw is None:
                continue
            code = alias.get((dim, raw.lower()))
            if code is None:
                report["flora_unmapped_outcomes"].append({"row": i, "dimension": dim, "value": raw}); continue
            con.execute("INSERT INTO replication_outcome (replication_link_id, dimension, code, quote, quote_source) VALUES (?,?,?,?,?)",
                        (link, dim, code, v.get(qc), v.get(sc)))
    return len(rows)


def load_fred(con, xlsx_path: Path, alias: dict, missing: set[str], report: dict) -> int:
    import pandas as pd  # already a dependency of import_xlsx.py
    df = pd.read_excel(xlsx_path)
    src = con.execute(
        "INSERT INTO source_dataset (name, version, url, licence, retrieved_at) VALUES (?,?,?,?,?)",
        ("FReD", file_version(xlsx_path), "https://github.com/forrtproject/FReD-data", None,
         datetime.now(timezone.utc).isoformat(timespec="seconds"))).lastrowid
    works = Works(con, report)
    types = {t for (t,) in con.execute("SELECT code FROM estimate_type")}
    prereg_seen: dict[int, str] = {}

    def estimate(claim_id, work_id, side, v, ref):
        n = to_int(v.get(f"n_{side}"))
        es_raw = v.get(f"es_value_{side}")
        typ = v.get(f"es_type_{side}")
        if typ and typ not in types:
            con.execute("INSERT INTO estimate_type (code, is_standardised) VALUES (?,?)", (typ, STANDARDISED.get(typ.lower())))
            types.add(typ)
        num = to_float(es_raw)
        comp_raw = v.get(f"pval_type_{side}")
        comp = P_COMPARATOR.get(comp_raw.strip('"')) if comp_raw else None   # some cells are quoted, e.g. '"<"'
        if comp_raw and comp is None:
            report["fred_unmapped_p_comparators"].append({"record": ref, "value": comp_raw})
        p = to_float(v.get(f"pval_value_{side}"))
        tails_raw = v.get(f"pval_tails_{side}")
        tails = int(tails_raw[0]) if tails_raw and tails_raw[0] in "12" else None
        nested_raw = (v.get(f"nested_{side}") or "").lower()
        if num is None and es_raw is None and n is None:
            return
        try:
            con.execute(
                "INSERT INTO estimate (claim_id, reported_in_work_id, study_label, n, type_code, value, value_reported, p_value, "
                "p_comparator, p_tails, nested, source_dataset_id, source_record_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (claim_id, work_id, v.get(f"study_{side}"), n, typ, num, None if num is not None else es_raw,
                 p if p is not None and 0 <= p <= 1 else None, comp, tails,
                 1 if nested_raw == "yes" else 0 if nested_raw == "no" else None, src, ref))
        except sqlite3.IntegrityError as e:
            report["fred_rejected_estimates"].append({"record": ref, "side": side, "error": str(e)})

    def prereg(work_id, url):
        if url and work_id not in prereg_seen:
            prereg_seen[work_id] = url
            con.execute("INSERT OR IGNORE INTO work_practice (work_id, practice, status, evidence_url, method, source_dataset_id) "
                        "VALUES (?, 'preregistration', 'yes', ?, 'curated', ?)", (work_id, url, src))

    for _, row in df.iterrows():
        v = {k: clean(x, missing) for k, x in row.items()}
        ref = f"FReD effect_id {v.get('effect_id')}"
        o = works.get(doi=v.get("doi_o"), title=v.get("title_o"), year=v.get("year_o"), journal=v.get("journal_o"), url=None, source_id=src, source_name="FReD")
        rw = works.get(doi=v.get("doi_r"), title=v.get("title_r"), year=v.get("year_r"), journal=v.get("journal_r"), url=v.get("url_r"), source_id=src, source_name="FReD")
        if o is None or rw is None or o == rw:
            report["fred_unidentifiable"].append({"record": ref}); continue
        works.byline(o, src, v.get("author_o")); works.byline(rw, src, v.get("author_r"))
        link = con.execute("SELECT replication_link_id FROM replication_link WHERE original_work_id=? AND replicating_work_id=? AND kind='replication'",
                           (o, rw)).fetchone()
        if link:
            link = link[0]
        else:
            report["fred_pairs_not_in_flora"].append({"record": ref, "doi_o": normalise_doi(v.get("doi_o")), "doi_r": normalise_doi(v.get("doi_r"))})
            link = con.execute("INSERT INTO replication_link (original_work_id, replicating_work_id, kind, source_dataset_id, source_record_ref) "
                               "VALUES (?,?,'replication',?,?)", (o, rw, src, ref)).lastrowid
        description = v.get("description") or v.get("claim_text_o")
        if not description:
            report["fred_no_claim_text"].append({"record": ref}); continue
        claim = con.execute("SELECT claim_id FROM claim WHERE work_id=? AND description=?", (o, description)).fetchone()
        claim = claim[0] if claim else con.execute(
            "INSERT INTO claim (work_id, description, claim_text, page, study_label, source_dataset_id) VALUES (?,?,?,?,?,?)",
            (o, description, v.get("claim_text_o"), v.get("claim_page_o"), v.get("study_o"), src)).lastrowid
        verdict = v.get("reported_success")
        code = alias.get(("replication", verdict.lower())) if verdict else None
        if verdict and code is None:
            report["fred_unmapped_outcomes"].append({"record": ref, "value": verdict})
        con.execute("INSERT OR IGNORE INTO claim_replication (claim_id, replication_link_id, code, quote, quote_source, source_dataset_id, source_record_ref) "
                    "VALUES (?,?,?,?,?,?,?)", (claim, link, code, v.get("reported_success_quote"), v.get("reported_success_quote_source"), src, ref))
        estimate(claim, o, "o", v, ref)
        estimate(claim, rw, "r", v, ref)
        prereg(o, v.get("prereg_o")); prereg(rw, v.get("prereg_r"))
    return len(df)


def cross_check(con: sqlite3.Connection) -> dict:
    """How Lighthouse, FLoRA and FReD fit together, measured on the loaded data."""
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    one = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    lh_works = "SELECT DISTINCT work_id FROM effect_work"
    out = {
        "works_total": one("SELECT count(*) FROM work"),
        "lighthouse_works": one(f"SELECT count(*) FROM ({lh_works})"),
        "lighthouse_works_in_replication_pairs": one(
            f"SELECT count(*) FROM ({lh_works}) w WHERE work_id IN (SELECT original_work_id FROM replication_link UNION SELECT replicating_work_id FROM replication_link)"),
        "effects_whose_foundational_paper_has_replications": one(
            "SELECT count(DISTINCT ew.effect_id) FROM effect_work ew JOIN replication_link l ON l.original_work_id = ew.work_id WHERE ew.role = 'foundational'"),
        "effects_total": one("SELECT count(*) FROM effect"),
        "pairs_total": one("SELECT count(*) FROM replication_link"),
        "claims": one("SELECT count(*) FROM claim"),
        "estimates": one("SELECT count(*) FROM estimate"),
    }
    # Lighthouse says: for effect E, paper R is a replication and paper O is foundational. Does FLoRA have the pair (O, R)?
    lh_pairs = q("""SELECT DISTINCT f.effect_id, f.work_id, r.work_id FROM effect_work f
                    JOIN effect_work r ON r.effect_id = f.effect_id AND r.role = 'replication'
                    WHERE f.role = 'foundational' AND f.work_id <> r.work_id""")
    known = {(o, rw) for o, rw in q("SELECT original_work_id, replicating_work_id FROM replication_link")}
    out["lighthouse_replication_claims"] = len(lh_pairs)
    out["lighthouse_replication_claims_confirmed_by_flora"] = sum((o, rw) in known for _, o, rw in lh_pairs)
    out["lighthouse_pairs_missing_from_flora"] = [
        {"effect": e, "original": d1, "replication": d2}
        for e, d1, d2 in q("""SELECT ef.slug, wo.doi, wr.doi FROM effect_work f
                              JOIN effect_work r ON r.effect_id = f.effect_id AND r.role = 'replication'
                              JOIN effect ef ON ef.effect_id = f.effect_id
                              JOIN work wo ON wo.work_id = f.work_id JOIN work wr ON wr.work_id = r.work_id
                              WHERE f.role = 'foundational' AND f.work_id <> r.work_id
                                AND NOT EXISTS (SELECT 1 FROM replication_link l WHERE l.original_work_id = f.work_id AND l.replicating_work_id = r.work_id)""")]
    # Role conflicts: Lighthouse calls a paper foundational, but FLoRA only knows it as a replication of something else.
    out["role_conflicts"] = [
        {"effect": e, "doi": d} for e, d in q("""SELECT DISTINCT ef.slug, w.doi FROM effect_work ew JOIN effect ef USING (effect_id) JOIN work w USING (work_id)
             WHERE ew.role = 'foundational'
               AND ew.work_id IN (SELECT replicating_work_id FROM replication_link)
               AND ew.work_id NOT IN (SELECT original_work_id FROM replication_link)""")]
    # FLoRA's pair verdict vs FReD's finding verdicts for the same pair.
    rows = q("""SELECT wo.doi, wr.doi, o.code, group_concat(DISTINCT cr.code) FROM replication_outcome o
                JOIN replication_link l ON l.replication_link_id = o.replication_link_id
                JOIN work wo ON wo.work_id = l.original_work_id JOIN work wr ON wr.work_id = l.replicating_work_id
                JOIN claim_replication cr ON cr.replication_link_id = o.replication_link_id
                WHERE o.dimension = 'replication' AND cr.code IS NOT NULL GROUP BY o.replication_link_id""")
    agree = Counter()
    disagreements = []
    for doi_o, doi_r, pair_code, finding_codes in rows:
        codes = set(finding_codes.split(","))
        if codes == {pair_code}:
            agree["all findings agree with the pair verdict"] += 1
        elif pair_code == "mixed" and len(codes) > 1:
            agree["pair is mixed and findings differ (consistent)"] += 1
        else:
            agree["findings disagree with the pair verdict"] += 1
            disagreements.append({"original": doi_o, "replication": doi_r, "flora_pair": pair_code, "fred_findings": sorted(codes)})
    out["flora_vs_fred_verdicts"] = dict(agree)
    out["verdict_disagreements"] = disagreements
    return out
