"""Load FLoRA (reference pairs) and FReD (findings and effect sizes) into the database. Used by db/build.py."""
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

from register import require_open
from suppression import Suppressions, author_keys, normalise_doi, orcid_id, record_key, work_keys

DIMENSION_COLUMNS = {
    # dimension: (verdict column, quote column, quote-source column)
    "replication": ("outcome_replication", "outcome_replication_quote", "out_quote_replication_source"),
    "computational": ("outcome_computation", "outcome_computational_quote", "out_quote_computational_source"),
    "robustness": ("outcome_robustness", "outcome_robustness_quote", "out_quote_robust_source"),
}
# Source column (without its _o/_r suffix) → work column.
WORK_COLUMNS = {"title": "title", "year": "publication_year", "volume": "volume", "issue": "issue", "pages": "pages",
                "language": "language", "url": "url", "oa_url": "oa_url", "oa_work_id": "openalex_id"}
REFERENCE_COLUMNS = {"apa_ref": "apa", "bibtex_ref": "bibtex", "ref": "apa", "bibtex": "bibtex"}
NAME_COLUMNS = {f"{c}_{side}" for c in ("author", *REFERENCE_COLUMNS) for side in "or"} | {"apa"}
# Derived from other columns, or hashes of them, so never stored.
DERIVED_COLUMNS = {"author_overlap_pct", "id_md5", "doi_o_hash", "doi_r_hash"}
# Copyright of publishers or authors, so neither stored nor kept as a leftover.
COPYRIGHTED_COLUMNS = {"abstract_o", "abstract_r"}
P_COMPARATOR = {"l (<)": "<", "<": "<", "e (=)": "=", '"="': "=", "=": "=", "g (>)": ">", ">": ">",
                "ge (>=)": ">=", "le (<=)": "<=", "<=": "<=", ">=": ">="}
STANDARDISED = {"d": 1, "g": 1, "r": 1, "etasq": 1, "etasq (partial)": 1, "beta (std)": 1, "r-squared": 1, "or": 0,
                "b (unstd)": 0, "test statistic": 0}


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
                current = self.con.execute("SELECT s.name FROM work w LEFT JOIN source_dataset d USING (source_dataset_id) LEFT JOIN source s USING (source_id) "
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

    def describe(self, work_id: int, source_id: int, v: dict, side: str, hide_references: bool) -> None:
        """Store what a source adds about a work; a value already known from another source is kept."""
        for base, column in WORK_COLUMNS.items():
            value = v.get(f"{base}_{side}")
            if column in ("title", "publication_year") or value is None:
                continue
            if column == "url" and normalise_doi(value):
                continue
            self.con.execute(f"UPDATE OR IGNORE work SET {column} = coalesce({column}, ?) WHERE work_id = ?", (value, work_id))
        if journal := v.get(f"journal_{side}"):
            self.con.execute("UPDATE work SET venue_id = ? WHERE work_id = ? AND venue_id IS NULL", (self.venue(journal), work_id))
        for a in v[f"author_{side}"] or []:
            self.con.execute("INSERT OR IGNORE INTO byline_author (work_id, source_dataset_id, position, given_name, family_name, "
                             "literal_name, orcid) VALUES (?,?,?,?,?,?,?)", (work_id, source_id, *a))
        for base, fmt in REFERENCE_COLUMNS.items():
            if (text := v.get(f"{base}_{side}")) and not hide_references:
                self.con.execute("INSERT OR IGNORE INTO work_reference (work_id, source_dataset_id, format, text) VALUES (?,?,?,?)",
                                 (work_id, source_id, fmt, text))


def parse_authors(text: str | None) -> list[tuple]:
    """(position, given, family, literal, orcid) per author. Some cells hold a plain name instead of JSON."""
    if not text:
        return []
    try:
        people = json.loads(text)
    except ValueError:
        people = [{"literal": text}]
    out = []
    for i, a in enumerate(people, start=1):
        given, family = (str(a.get(k) or "").strip() or None for k in ("given", "family"))
        literal = str(a.get("name") or a.get("literal") or "").strip() or None
        if given or family or literal:
            out.append((i, given, family, literal, orcid_id(a.get("ORCID"))))
    return out


def add_source(con, name: str, version: str | None, url: str | None) -> int:
    terms = require_open(name)
    con.execute("INSERT OR IGNORE INTO source (name, url, licence, attribution) VALUES (?,?,?,?)", (name, url, terms["licence"], terms["attribution"]))
    return con.execute(
        "INSERT INTO source_dataset (source_id, version, retrieved_at) SELECT source_id, ?, ? FROM source WHERE name = ?",
        (version, datetime.now(timezone.utc).isoformat(timespec="seconds"), name)).lastrowid


def add_record(con, dataset_id: int, key: str) -> int:
    return con.execute("INSERT INTO source_record (source_dataset_id, record_key) VALUES (?,?)", (dataset_id, key)).lastrowid


def same(raw: str, stored: object) -> bool:
    if stored is None:
        return False
    if isinstance(stored, (int, float)):
        return to_float(raw) == float(stored)
    return raw.strip() == str(stored).strip()


def store_leftovers(con, record_id: int, raw: dict, stored: dict) -> None:
    """Keep every source cell that cannot be read back from the modelled tables."""
    con.executemany("INSERT INTO source_value (source_record_id, field, value) VALUES (?,?,?)",
                    [(record_id, k, str(x)) for k, x in raw.items()
                     if x is not None and k not in DERIVED_COLUMNS | COPYRIGHTED_COLUMNS and not (stored.get(k) is True or same(str(x), stored.get(k)))])


def read_rows(path: Path, missing: set[str]) -> list[dict]:
    if path.suffix == ".xlsx":
        import pandas as pd
        rows = pd.read_excel(path, dtype=str).to_dict("records")
    else:
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    return [{k: clean(x, missing) for k, x in r.items()} for r in rows]


class PairLoader:
    """What FLoRA and FReD rows share: two papers, the pair they form, and the record that reports it."""

    def __init__(self, con, dataset_id: int, source_name: str, suppressions: Suppressions, report: dict):
        self.con, self.dataset_id, self.source_name = con, dataset_id, source_name
        self.suppressions, self.report = suppressions, report
        self.works = Works(con, report)
        self.pending: list[tuple[int, dict, dict, dict]] = []
        self.keys: Counter = Counter()

    def redact(self, raw: dict) -> dict[str, bool] | None:
        """Strip erased authors from the row. Returns which sides hide references, or None to skip the row."""
        hidden = {}
        for side in "or":
            keys = work_keys(*(raw.get(f"{c}_{side}") for c in ("doi", "title", "year", "url")))
            if self.suppressions.blocks("work", keys):
                return None
            people = parse_authors(raw.get(f"author_{side}"))
            kept = [(a[0], None, None, None, None) if self.suppressions.blocks("author", author_keys(*a[1:])) else a for a in people]
            hidden[side] = kept != people or self.suppressions.blocks("references", keys)
            if hidden[side]:
                for base in REFERENCE_COLUMNS:
                    raw.pop(f"{base}_{side}", None)
                raw.pop(f"author_{side}", None)
            raw[f"_author_{side}"] = kept
        return hidden

    def load(self, raw: dict, key: str, kind: str | None) -> tuple[int, int, int, int, dict, dict] | None:
        """Store one row: (record, pair, original, replicating, cells, cells known to be stored), or None if skipped."""
        self.keys[key] += 1
        if self.keys[key] > 1:
            key = f"{key} #{self.keys[key]}"
        hidden = self.redact(raw)
        if hidden is None or self.suppressions.blocks("record", [record_key(self.source_name, key)]):
            self.report["suppressed_rows"].append({"source": self.source_name})
            return None
        v = defaultdict(lambda: None, raw)
        for side in "or":
            v[f"author_{side}"] = raw.pop(f"_author_{side}")
        record = add_record(self.con, self.dataset_id, key)
        before = self.con.execute("SELECT coalesce(max(work_id), 0) FROM work").fetchone()[0]
        o, rw = (self.works.get(doi=v[f"doi_{s}"], title=v[f"title_{s}"], year=v[f"year_{s}"], journal=v[f"journal_{s}"],
                                url=v[f"url_{s}"], source_id=self.dataset_id, source_name=self.source_name) for s in "or")
        prefix = self.source_name.lower()
        problem = ("unidentifiable" if o is None or rw is None else "self_pairs" if o == rw
                   else None if kind in ("replication", "reproduction") else "unknown_type")
        if problem:
            self.con.execute("DELETE FROM work WHERE work_id > ?", (before,))
            self.report[f"{prefix}_{problem}"].append({"record": key, "doi": normalise_doi(v["doi_o"]), "type": kind})
            store_leftovers(self.con, record, raw, {})
            return None
        for work, side in ((o, "o"), (rw, "r")):
            self.works.describe(work, self.dataset_id, v, side, hidden[side])
        self.con.execute("INSERT OR IGNORE INTO replication_link (original_work_id, replicating_work_id, kind) VALUES (?,?,?)", (o, rw, kind))
        overlap = to_float(v["author_overlap"])
        self.con.execute("UPDATE replication_link SET author_overlap = coalesce(author_overlap, ?) "
                         "WHERE original_work_id = ? AND replicating_work_id = ? AND kind = ?",
                         (int(overlap) if overlap is not None else None, o, rw, kind))
        link = self.con.execute("SELECT replication_link_id FROM replication_link WHERE original_work_id = ? AND replicating_work_id = ? "
                                "AND kind = ?", (o, rw, kind)).fetchone()[0]
        self.con.execute("INSERT INTO replication_link_source (source_record_id, replication_link_id) VALUES (?,?)", (record, link))
        stored: dict = {"type": kind}
        self.pending.append((record, raw, stored, {"o": o, "r": rw, "link": link}))
        return record, link, o, rw, v, stored

    def finish(self) -> None:
        """Runs after all rows, because later rows can still change a work's title or year."""
        con = self.con
        columns = ", ".join(f"w.{c}" for c in WORK_COLUMNS.values())
        for record, raw, stored, ids in self.pending:
            stored["author_overlap"] = con.execute("SELECT author_overlap FROM replication_link WHERE replication_link_id = ?", (ids["link"],)).fetchone()[0]
            for side in "or":
                doi, journal, *values = con.execute(f"SELECT w.doi, v.name, {columns} FROM work w LEFT JOIN venue v USING (venue_id) "
                                                    "WHERE w.work_id = ?", (ids[side],)).fetchone()
                stored.update({f"{c}_{side}": x for c, x in zip(WORK_COLUMNS, values)})
                stored[f"journal_{side}"] = journal
                if doi and normalise_doi(raw.get(f"doi_{side}")) == doi:
                    stored[f"doi_{side}"] = True
                if doi and normalise_doi(raw.get(f"url_{side}")) == doi:
                    stored[f"url_{side}"] = True
                names = con.execute("SELECT position, given_name, family_name, literal_name, orcid FROM byline_author "
                                    "WHERE work_id = ? AND source_dataset_id = ? ORDER BY position", (ids[side], self.dataset_id)).fetchall()
                stored[f"author_{side}"] = names == parse_authors(raw.get(f"author_{side}"))
                refs = dict(con.execute("SELECT format, text FROM work_reference WHERE work_id = ? AND source_dataset_id = ?", (ids[side], self.dataset_id)))
                stored.update({f"{c}_{side}": refs.get(f) for c, f in REFERENCE_COLUMNS.items()})
            store_leftovers(con, record, raw, stored)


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


def outcome_code(alias: dict, dimension: str, raw: str, stored: dict, column: str) -> str | None:
    """FLoRA reserves 'unrecognised' for values outside its vocabulary; the raw value then stays in source_value."""
    code = alias.get((dimension, raw.lower()))
    if code:
        stored[column] = True
    return code or alias.get((dimension, "unrecognised"))


def overall_outcome(v: dict, kind: str) -> dict:
    """FLoRA's overall outcome columns, rebuilt from the per-dimension ones; a source cell is kept only when it differs."""
    used = [(dim.capitalize(), *(v[c] for c in columns)) for dim, columns in DIMENSION_COLUMNS.items()]
    label = "{0}: {1}" if kind == "reproduction" else "{1}"
    join = lambda i: " || ".join(label.format(u[0], u[i]) for u in used if u[i])  # noqa: E731
    return {"outcome": ", ".join(u[1] for u in used if u[1]), "outcome_quote": join(2), "outcome_quote_source": join(3)}


def load_flora(con, rows: list[dict], version: str, url: str | None, alias: dict, report: dict,
               suppressions: Suppressions | None = None) -> int:
    loader = PairLoader(con, add_source(con, "FLoRA", version, url), "FLoRA", suppressions or Suppressions(), report)
    for raw in rows:
        raw = dict(raw)
        kind = (raw.get("type") or "").lower()
        key = raw.pop("id", None) or f"{kind}: {raw.get('doi_o') or raw.get('title_o')} > {raw.get('doi_r') or raw.get('url_r') or raw.get('title_r')}"
        loaded = loader.load(raw, key, kind)
        if loaded is None:
            continue
        record, link, _, _, v, stored = loaded
        if con.execute("SELECT count(*) FROM replication_link_source s JOIN source_record r USING (source_record_id) "
                       "WHERE s.replication_link_id = ? AND r.source_dataset_id = ?", (link, loader.dataset_id)).fetchone()[0] > 1:
            report["flora_duplicate_pairs"].append({"record": key, "doi_o": normalise_doi(v["doi_o"]), "doi_r": normalise_doi(v["doi_r"])})
        stored["source_display_id"] = v["flora_id"]
        stored.update(overall_outcome(v, kind))
        for dim, (vc, qc, sc) in DIMENSION_COLUMNS.items():
            if v[vc] is None:
                continue
            code = outcome_code(alias, dim, v[vc], stored, vc)
            if not stored.get(vc):
                report["flora_unmapped_outcomes"].append({"record": key, "dimension": dim, "value": v[vc]})
            if code is None:
                continue
            con.execute("INSERT INTO replication_outcome (source_record_id, dimension, code, quote, quote_source) VALUES (?,?,?,?,?)",
                        (record, dim, code, v[qc], v[sc]))
            stored.update({qc: v[qc], sc: v[sc]})
    loader.finish()
    return len(rows)


def add_estimate(con, claim_id: int, work_id: int, side: str, v: dict, stored: dict, key: str, report: dict) -> int | None:
    c = lambda name: f"{name}_{side}"  # noqa: E731
    n, num, typ = to_int(v[c("n")]), to_float(v[c("es_value")]), v[c("es_type")]
    p = to_float(v[c("pval_value")])
    p = p if p is not None and 0 <= p <= 1 else None
    if n is None and v[c("es_value")] is None and p is None:
        return None
    if typ:
        con.execute("INSERT OR IGNORE INTO estimate_type (code, is_standardised) VALUES (?,?)", (typ, STANDARDISED.get(typ.lower())))
    comp_raw, tails_raw, nested_raw = v[c("pval_type")], v[c("pval_tails")], v[c("nested")]
    comp = P_COMPARATOR.get(comp_raw.strip('"')) if comp_raw else None
    if comp_raw and comp is None:
        report["fred_unmapped_p_comparators"].append({"record": key, "value": comp_raw})
    tails = int(tails_raw[0]) if tails_raw and tails_raw[0] in "12" else None
    nested = {"yes": 1, "no": 0}.get((nested_raw or "").lower())
    values = {"claim_id": claim_id, "reported_in_work_id": work_id, "study_label": v[c("study")], "n": n, "type_code": typ,
              "value": num, "value_reported": None if num is not None else v[c("es_value")], "p_value": p, "p_comparator": comp,
              "p_tails": tails, "nested": nested, "derivation": v[c("es_repr")], "not_convertible_reason": v[c("es_not_convertible")]}
    stored.update({c("study"): values["study_label"], c("n"): n, c("es_type"): typ, c("es_value"): num if num is not None else v[c("es_value")],
                   c("pval_value"): p, c("pval_type"): comp is not None, c("pval_tails"): tails is not None, c("nested"): nested is not None,
                   c("es_repr"): values["derivation"], c("es_not_convertible"): values["not_convertible_reason"]})
    found = con.execute("SELECT estimate_id FROM estimate WHERE " + " AND ".join(f"{k} IS ?" for k in values), tuple(values.values())).fetchone()
    return found[0] if found else con.execute(
        f"INSERT INTO estimate ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", tuple(values.values())).lastrowid


def load_fred(con, rows: list[dict], version: str, alias: dict, report: dict, suppressions: Suppressions | None = None) -> int:
    loader = PairLoader(con, add_source(con, "FReD", version, "https://github.com/forrtproject/FReD-data"), "FReD",
                        suppressions or Suppressions(), report)
    for raw in rows:
        raw = dict(raw)
        key = raw.pop("effect_uid", None) or f"effect_id {raw.get('effect_id')}"
        loaded = loader.load(raw, key, "replication")
        if loaded is None:
            continue
        record, link, o, rw, v, stored = loaded
        if not con.execute("SELECT 1 FROM replication_link_source s JOIN source_record r USING (source_record_id) "
                           "WHERE s.replication_link_id = ? AND r.source_dataset_id <> ?", (link, loader.dataset_id)).fetchone():
            report["fred_pairs_not_in_flora"].append({"record": key, "doi_o": normalise_doi(v["doi_o"]), "doi_r": normalise_doi(v["doi_r"])})
        for work, side in ((o, "o"), (rw, "r")):
            if url := v[f"prereg_{side}"]:
                practice = (work, "preregistration", "curated", loader.dataset_id)
                con.execute("INSERT OR IGNORE INTO work_practice (work_id, practice, method, source_dataset_id, status) VALUES (?,?,?,?,'yes')", practice)
                con.execute("INSERT OR IGNORE INTO work_practice_evidence (work_id, practice, method, source_dataset_id, url) VALUES (?,?,?,?,?)",
                            (*practice, url))
                stored[f"prereg_{side}"] = url
        description = v["description"] or v["claim_text_o"]
        if not description:
            report["fred_no_claim_text"].append({"record": key})
            continue
        tags = {t.strip() for t in (v["tags"] or "").split(",")} - {""}
        claim = con.execute("SELECT claim_id FROM claim WHERE work_id = ? AND description = ?", (o, description)).fetchone()
        if claim:
            claim = claim[0]
        else:
            claim = con.execute("INSERT INTO claim (work_id, description, claim_text, page, discipline_label) VALUES (?,?,?,?,?)",
                                (o, description, v["claim_text_o"], v["claim_page_o"], v["discipline"])).lastrowid
            for t in sorted(tags):
                con.execute("INSERT OR IGNORE INTO keyword (name) VALUES (?)", (t,))
                con.execute("INSERT INTO claim_keyword (claim_id, keyword_id) SELECT ?, keyword_id FROM keyword WHERE name = ?", (claim, t))
        text, page, discipline = con.execute("SELECT claim_text, page, discipline_label FROM claim WHERE claim_id = ?", (claim,)).fetchone()
        stored_tags = {t for (t,) in con.execute("SELECT name FROM claim_keyword JOIN keyword USING (keyword_id) WHERE claim_id = ?", (claim,))}
        stored.update({"description": v["description"] and description, "claim_text_o": text, "claim_page_o": page,
                       "discipline": discipline, "tags": tags == stored_tags})
        verdict = v["reported_success"]
        code = outcome_code(alias, "replication", verdict, stored, "reported_success") if verdict else None
        if verdict and not stored.get("reported_success"):
            report["fred_unmapped_outcomes"].append({"record": key, "value": verdict})
        con.execute("INSERT INTO claim_replication (source_record_id, claim_id, code, quote, quote_source) VALUES (?,?,?,?,?)",
                    (record, claim, code, v["reported_success_quote"], v["reported_success_quote_source"]))
        stored.update({c: v[c] for c in ("reported_success_quote", "reported_success_quote_source")})
        for work, side in ((o, "o"), (rw, "r")):
            if estimate := add_estimate(con, claim, work, side, v, stored, key, report):
                con.execute("INSERT INTO claim_replication_estimate (source_record_id, estimate_id) VALUES (?,?)", (record, estimate))
    loader.finish()
    return len(rows)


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
    rows = q("""SELECT wo.doi, wr.doi, o.code, group_concat(DISTINCT cr.code) FROM v_replication_outcome o
                JOIN replication_link l ON l.replication_link_id = o.replication_link_id
                JOIN work wo ON wo.work_id = l.original_work_id JOIN work wr ON wr.work_id = l.replicating_work_id
                JOIN replication_link_source s ON s.replication_link_id = o.replication_link_id
                JOIN claim_replication cr ON cr.source_record_id = s.source_record_id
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
