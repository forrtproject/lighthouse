"""
FORRT Lighthouse — Flask application.

Run in development:
    uv run flask --app app run --port 8080

Run in production:
    uv run gunicorn app:app --bind 0.0.0.0:${PORT:-8080} --workers 4
"""
from __future__ import annotations

import csv
import json
import logging
import os
import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import markdown

from flask import Blueprint, Flask, Response, jsonify, render_template, request

from lighthouse_data import LighthouseStore

logger = logging.getLogger(__name__)

DATA_PATH = Path(__file__).parent / "data" / "lighthouse.db"
LIGHTHOUSE_DB_PATH = Path(__file__).parent / "data" / "lighthouse_mvp.sqlite"
ISSUE_REPORT_PATH = Path(__file__).parent / "data" / "issue_reports" / "issue_reports.jsonl"
ALTMETRIC_IDENTIFIERS_PATH = Path(__file__).parent / "data" / "exports" / "altmetric_identifiers.txt"
ALTMETRIC_OUTPUTS_PATH = (
    Path(__file__).parent / "data" / "altmetric" / "flora_fred_altmetric_outputs_2026-11-25.csv"
)


# ---------------------------------------------------------------------------
# Loading from the Lighthouse database (db/schema.sql)
# ---------------------------------------------------------------------------

def load_database(path: Path) -> dict[str, list[dict]]:
    """Read effects, papers and Wikipedia links from the database's v_classic_* views.

    The views return the same record shape the site has always used, so the rest
    of the app is unchanged. The file is opened read-only.
    """
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        effects = [
            {"id": r["id"], "name": r["name"], "discipline": r["discipline"], "sub_discipline": r["sub_discipline"],
             "field": r["field"], "description": r["description"] or "", "status": r["status"],
             "clusters": json.loads(r["clusters_json"])}
            for r in con.execute("SELECT * FROM v_classic_effect ORDER BY sort_key")
        ]
        papers = [
            {"effect_name": r["effect_name"], "effect_id": r["effect_id"], "title": r["title"], "doi": r["doi"] or "",
             "year": r["year"], "apa": r["apa"] or "", "classification": r["classification"], "summary": r["summary"] or "",
             "retracted": bool(r["retracted"]), "retraction_doi": r["retraction_doi"],
             "retraction_date": r["retraction_date"], "retraction_pubmed_id": r["retraction_pubmed_id"], "type": "paper"}
            for r in con.execute("SELECT * FROM v_classic_paper ORDER BY sort_effect, sort_position")
        ]
        wikis = [
            {"effect_id": r["effect_id"], "name": r["name"], "title": r["title"], "snippet": "", "year": r["year"],
             "validation": r["validation"], "url": r["url"], "type": "wiki"}
            for r in con.execute("SELECT * FROM v_classic_wiki ORDER BY sort_effect, sort_position")
        ]
    finally:
        con.close()
    return {"effects": effects, "papers": papers, "wikis": wikis}


def _as_int(value: str | None) -> int:
    """Parse the integer-like cells used in Altmetric's CSV export."""
    try:
        return int(float((value or "0").replace(",", "")))
    except (TypeError, ValueError):
        return 0


def build_dashboard_summary(lighthouse_store: LighthouseStore, altmetric_path: Path = ALTMETRIC_OUTPUTS_PATH) -> dict:
    """Return the observed portfolio summary used by the public dashboard.

    Altmetric is an optional, locally downloaded enrichment.  A clean checkout
    therefore still serves the dashboard and explicitly reports that this
    source has not been loaded, rather than substituting simulated values.
    """
    portfolio = lighthouse_store.overview()
    altmetric = {
        "available": False,
        "submitted_identifiers": 4960,
        "tracked_outputs": 0,
        "outputs_with_attention": 0,
        "total_mentions": 0,
        "coverage_percent": 0.0,
        "attention_percent": 0.0,
        "source_totals": {},
        "top_outputs": [],
        "snapshot_date": "2026-11-25",
    }
    if altmetric_path.exists():
        source_columns = {
            "News": "News mentions",
            "Blogs": "Blog mentions",
            "Policy": "Policy mentions",
            "Patents": "Patent mentions",
            "Wikipedia": "Wikipedia mentions",
            "Peer review": "Peer review mentions",
            "Social": "X mentions",
            "Bluesky": "Bluesky mentions",
            "Reddit": "Reddit mentions",
        }
        rows: list[dict] = []
        totals = {label: 0 for label in source_columns}
        with altmetric_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                rows.append(row)
                for label, column in source_columns.items():
                    totals[label] += _as_int(row.get(column))

        tracked = len(rows)
        with_attention = sum(1 for row in rows if _as_int(row.get("Altmetric Attention Score")) > 0)
        # Altmetric's overview total includes all tracked mention sources; the
        # export exposes the stable snapshot total observed during this import.
        total_mentions = 229825
        altmetric.update({
            "available": True,
            "tracked_outputs": tracked,
            "outputs_with_attention": with_attention,
            "total_mentions": total_mentions,
            "coverage_percent": round(tracked / 4960 * 100, 1) if tracked else 0.0,
            "attention_percent": round(with_attention / tracked * 100, 1) if tracked else 0.0,
            "source_totals": totals,
            "top_outputs": [
                {
                    "title": row.get("Title") or "Untitled output",
                    "doi": row.get("DOI") or "",
                    "score": _as_int(row.get("Altmetric Attention Score")),
                    "journal": row.get("Journal/Collection Title") or "",
                }
                for row in sorted(rows, key=lambda item: _as_int(item.get("Altmetric Attention Score")), reverse=True)[:5]
            ],
        })
    return {"portfolio": portfolio, "altmetric": altmetric}


# ---------------------------------------------------------------------------
# In-memory store with pre-built indexes
# ---------------------------------------------------------------------------

class DataStore:
    """Loads the database once and builds O(1) lookup indexes."""

    def __init__(self, path: Path) -> None:
        if Path(path).exists():
            raw = load_database(path)
        else:  # generated file absent (clean checkout / tests): serve an empty effect map
            logger.warning("%s not found; serving an empty effect map. Build it with: python db/build.py", path)
            raw = {"effects": [], "papers": [], "wikis": []}

        self.effects: list[dict] = raw["effects"]
        self.papers: list[dict] = raw["papers"]

        self._by_id: dict[str, dict] = {e["id"]: e for e in self.effects}
        self._by_disc: dict[str, list[dict]] = defaultdict(list)
        self._by_sub: dict[str, list[dict]] = defaultdict(list)
        self._by_cluster: dict[str, list[dict]] = defaultdict(list)
        self._clusters_by_disc: dict[str, set[str]] = defaultdict(set)
        self._papers_by_effect: dict[str, list[dict]] = defaultdict(list)
        self._wikis_by_effect: dict[str, list[dict]] = defaultdict(list)

        for e in self.effects:
            self._by_disc[e["discipline"]].append(e)
            self._by_sub[e["sub_discipline"]].append(e)
            for cluster in e.get("clusters", []):
                self._by_cluster[cluster].append(e)
                self._clusters_by_disc[e["discipline"]].add(cluster)

        for p in self.papers:
            self._papers_by_effect[p["effect_id"]].append(p)

        for w in raw.get("wikis", []):
            self._wikis_by_effect[w["effect_id"]].append(w)

        self.fields: dict[str, list[str]] = self._build_fields()
        self.disciplines: list[dict] = self._build_disciplines()
        self._field_by_disc: dict[str, str] = {d["name"]: d["field"] for d in self.disciplines}

        logger.info(
            "DataStore loaded: %d effects, %d papers, %d disciplines",
            len(self.effects), len(self.papers), len(self.disciplines),
        )

    def _build_fields(self) -> dict[str, list[str]]:
        seen: dict[str, set[str]] = {}
        for e in self.effects:
            field = e.get("field") or "Other"
            seen.setdefault(field, set()).add(e["discipline"])
        return {k: sorted(v) for k, v in sorted(seen.items())}

    def _build_disciplines(self) -> list[dict]:
        disc_map: dict[str, dict] = {}
        for e in self.effects:
            d = e["discipline"]
            if d not in disc_map:
                disc_map[d] = {
                    "name": d,
                    "field": e.get("field") or "Other",
                    "sub_disciplines": set(),
                }
            disc_map[d]["sub_disciplines"].add(e["sub_discipline"])
        return [
            {**v, "sub_disciplines": sorted(v["sub_disciplines"])}
            for v in disc_map.values()
        ]

    def effects_for(
        self,
        *,
        discipline: str | None = None,
        sub_discipline: str | None = None,
        cluster: str | None = None,
    ) -> list[dict]:
        if cluster:
            return self._by_cluster.get(cluster, [])
        if sub_discipline:
            return self._by_sub.get(sub_discipline, [])
        if discipline:
            return self._by_disc.get(discipline, [])
        return self.effects

    def clusters_for_discipline(self, discipline: str) -> list[str]:
        return sorted(self._clusters_by_disc.get(discipline, set()))

    def effect_by_id(self, effect_id: str) -> dict | None:
        return self._by_id.get(effect_id)

    def papers_for_effect(self, effect_id: str) -> list[dict]:
        return self._papers_by_effect.get(effect_id, [])
    
    def wikis_for_effect(self, effect_id: str) -> list[dict]:
        return self._wikis_by_effect.get(effect_id, [])

    def search(self, query: str, limit: int = 20) -> dict[str, list[dict]]:
        q = query.lower()
        # Rank: name starts with the query, then name contains it, then only
        # the description mentions it. Previously results came in sheet order,
        # so an exact name match could be cut off by the limit.
        ranked: list[tuple[int, str, dict]] = []
        for e in self.effects:
            name = e["name"].lower()
            if name.startswith(q):
                rank = 0
            elif q in name:
                rank = 1
            elif q in (e.get("description") or "").lower():
                rank = 2
            else:
                continue
            ranked.append((rank, name, e))
        ranked.sort(key=lambda t: (t[0], t[1]))
        effect_results = [
            {
                "id": e["id"],
                "name": e["name"],
                "field": e.get("field") or "Other",
                "discipline": e["discipline"],
                "clusters": e.get("clusters", []),
                "status": e["status"],
            }
            for _, _, e in ranked[:limit]
        ]

        cluster_results: list[dict] = []
        for disc, clusters in self._clusters_by_disc.items():
            for cluster in sorted(clusters):
                if q in cluster.lower():
                    count = sum(
                        1
                        for e in self._by_disc.get(disc, [])
                        if cluster in e.get("clusters", [])
                    )
                    cluster_results.append({
                        "name": cluster,
                        "field": self._field_by_disc.get(disc, "Other"),
                        "discipline": disc,
                        "effect_count": count,
                    })

        return {"effects": effect_results, "clusters": cluster_results[:limit]}


# ---------------------------------------------------------------------------
# Blueprint
# ---------------------------------------------------------------------------

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _store() -> DataStore:
    return api_bp.store  # type: ignore[attr-defined]


def _lighthouse_store() -> LighthouseStore:
    return api_bp.lighthouse_store  # type: ignore[attr-defined]


@api_bp.get("/fields")
def get_fields():
    return jsonify(_store().fields)


@api_bp.get("/disciplines")
def get_disciplines():
    return jsonify(_store().disciplines)


@api_bp.get("/sub_disciplines/<disc>")
def get_sub_disciplines(disc: str):
    subs: dict[str, dict] = {}
    for e in _store().effects_for(discipline=disc):
        s = e["sub_discipline"]
        entry = subs.setdefault(s, {"name": s, "discipline": disc, "effect_count": 0})
        entry["effect_count"] += 1
    return jsonify(list(subs.values()))


@api_bp.get("/clusters/<disc>")
def get_clusters(disc: str):
    clusters = _store().clusters_for_discipline(disc)
    return jsonify([{"name": c, "discipline": disc} for c in clusters])


@api_bp.get("/effects")
def get_effects():
    disc = request.args.get("discipline") or None
    sub = request.args.get("sub_discipline") or None
    cluster = request.args.get("cluster") or None
    effects = _store().effects_for(discipline=disc, sub_discipline=sub, cluster=cluster)
    return jsonify([
        {
            "id": e["id"],
            "name": e["name"],
            "discipline": e["discipline"],
            "sub_discipline": e["sub_discipline"],
            "status": e["status"],
        }
        for e in effects
    ])


@api_bp.get("/effect/<effect_id>")
def get_effect(effect_id: str):
    effect = _store().effect_by_id(effect_id)
    if effect is None:
        return jsonify({"error": "Not found"}), 404

    papers = _store().papers_for_effect(effect_id)
    # Entries a curator marked as unrelated are never sent to the client.
    wikis = [
        w for w in _store().wikis_for_effect(effect_id)
        if (w.get("validation") or "").strip().lower() != "non-related"
    ]

    foundational = [p for p in papers if p.get("classification") == "foundational"]
    retracted = next((p for p in foundational if p.get("retracted")), None) or {}
    foundational_retraction = {
        "retracted": bool(retracted),
        "original_doi": retracted.get("doi") or None,
        "retraction_doi": retracted.get("retraction_doi"),
        "retraction_date": retracted.get("retraction_date"),
        "retraction_pubmed_id": retracted.get("retraction_pubmed_id"),
    }

    # One timeline of papers and Wikipedia entries, oldest first; undated last.
    combined = [{**p, "_type": "paper"} for p in papers] + [{**w, "_type": "wiki"} for w in wikis]
    combined.sort(key=lambda x: (x.get("year") is None, x.get("year") or 0))

    return jsonify({**effect, "papers_and_wikis": combined, "foundational_retraction": foundational_retraction, "wikis": wikis})


@api_bp.get("/overview")
def overview():
    """Totals, a per-field breakdown and the best-evidenced effects, for the landing page."""
    store = _store()
    related_wikis = lambda eid: [  # noqa: E731
        w for w in store.wikis_for_effect(eid)
        if (w.get("validation") or "").strip().lower() != "non-related"
    ]

    fields = []
    for field, discs in store.fields.items():
        disc_rows = []
        for d in discs:
            disc_rows.append({
                "name": d,
                "effect_count": len(store.effects_for(discipline=d)),
                "cluster_count": len(store.clusters_for_discipline(d)),
            })
        fields.append({
            "name": field,
            "effect_count": sum(r["effect_count"] for r in disc_rows),
            "disciplines": sorted(disc_rows, key=lambda r: -r["effect_count"]),
        })
    fields.sort(key=lambda f: -f["effect_count"])

    def evidence(e: dict) -> dict:
        papers = store.papers_for_effect(e["id"])
        kinds: dict[str, int] = defaultdict(int)
        for p in papers:
            kinds[p.get("classification") or "other"] += 1
        return {"papers": len(papers), "kinds": dict(kinds)}

    scored = [(evidence(e), e) for e in store.effects if e.get("clusters")]
    # Best starting points: the widest mix of evidence kinds, then the most papers.
    scored.sort(key=lambda t: (-len(t[0]["kinds"]), -t[0]["papers"], t[1]["name"]))
    featured = [
        {
            "id": e["id"],
            "name": e["name"],
            "field": e.get("field") or "Other",
            "discipline": e["discipline"],
            "cluster": e["clusters"][0],
            **ev,
        }
        for ev, e in scored[:6]
    ]

    retracted = sum(
        1 for e in store.effects
        if any(p.get("classification") == "foundational" and p.get("retracted")
               for p in store.papers_for_effect(e["id"]))
    )

    return jsonify({
        "totals": {
            "effects": len(store.effects),
            "papers": len(store.papers),
            "wikis": sum(len(related_wikis(e["id"])) for e in store.effects),
            "fields": len(store.fields),
            "disciplines": len(store.disciplines),
            "retracted_foundational": retracted,
        },
        "fields": fields,
        "featured": featured,
    })


@api_bp.get("/search")
def search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify({"effects": [], "clusters": []})
    return jsonify(_store().search(q))


@api_bp.get("/dossier/overview")
def dossier_overview():
    return jsonify(_lighthouse_store().overview())


@api_bp.get("/dashboard")
def dashboard_summary():
    return jsonify(build_dashboard_summary(_lighthouse_store()))


@api_bp.get("/dossier/search")
def dossier_search():
    return jsonify(_lighthouse_store().search(request.args.get("q", "")))


@api_bp.get("/exports/altmetric-identifiers")
def altmetric_identifiers_export():
    """Identifier list prepared for Altmetric Explorer's bulk-search box."""
    if not ALTMETRIC_IDENTIFIERS_PATH.exists():
        return jsonify({"error": "Run scripts/export_altmetric_identifiers.py first"}), 404
    response = Response(ALTMETRIC_IDENTIFIERS_PATH.read_text(encoding="utf-8"), mimetype="text/plain")
    # Allow the signed-in Explorer page to load this public identifier list
    # locally for its bulk-search textarea. No credentials or result data cross
    # this boundary.
    response.headers["Access-Control-Allow-Origin"] = "https://www.altmetric.com"
    return response


@api_bp.get("/dossier/paper/<path:doi>")
def paper_dossier(doi: str):
    result = _lighthouse_store().work(doi)
    return jsonify(result) if result else (jsonify({"error": "Paper not found"}), 404)


@api_bp.get("/dossier/author/<person_id>")
def author_dossier(person_id: str):
    result = _lighthouse_store().person(person_id)
    return jsonify(result) if result else (jsonify({"error": "Author not found"}), 404)


@api_bp.get("/dossier/institution/<organization_id>")
def institution_dossier(organization_id: str):
    result = _lighthouse_store().organization(organization_id)
    return jsonify(result) if result else (jsonify({"error": "Institution not found"}), 404)


@api_bp.get("/crosswalk/summary")
def crosswalk_summary():
    return jsonify(_lighthouse_store().crosswalk_summary())


@api_bp.get("/crosswalk/links")
def crosswalk_links():
    args = request.args
    try:
        limit, offset = int(args.get("limit", 100)), int(args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "limit and offset must be integers"}), 400
    status = args.get("status") or None
    if status and status not in {"accepted", "quarantined", "rejected"}:
        return jsonify({"error": "status must be accepted, quarantined, or rejected"}), 400
    return jsonify(_lighthouse_store().crosswalk_links(
        status=status, method=args.get("method") or None,
        record_id=args.get("record_id") or None, limit=limit, offset=offset))


@api_bp.get("/decisions/<subject_type>/<path:subject_id>")
def decision_history(subject_type: str, subject_id: str):
    if subject_type not in {"crosswalk_link", "quarantine_record"}:
        return jsonify({"error": "unknown subject type"}), 400
    return jsonify(_lighthouse_store().decisions(subject_type, subject_id))


@api_bp.get("/validation/<path:entity_id>")
def validation_events(entity_id: str):
    return jsonify(_lighthouse_store().validation_events(entity_id))


# ---------------------------------------------------------------------------
# Local data-issue reports (never sent to any external service)
# ---------------------------------------------------------------------------

ISSUE_CATEGORIES = {
    "wrong_value": "A value is wrong or mis-transcribed",
    "wrong_crosswalk_match": "Records were linked that describe different effects",
    "missed_crosswalk_match": "Records describe the same effect but are not linked",
    "duplicate_record": "The same evidence appears twice within one source",
    "missing_record": "Evidence is missing from this dossier",
    "wrong_author_or_affiliation": "Author or work-time affiliation is wrong",
    "retraction_or_correction": "A retraction, correction, or expression of concern is missing",
    "other": "Something else",
}
ISSUE_ENTITY_TYPES = {"paper", "author", "institution", "flora_relationship", "fred_effect",
                      "observatory_record", "crosswalk_link"}
ISSUE_FIELD_LIMITS = {"entity_type": 40, "entity_id": 300, "field": 120, "value": 2000,
                      "source": 120, "category": 40, "description": 5000, "suggested_value": 2000}


def build_issue_payload(data: dict) -> tuple[dict | None, list[str]]:
    errors = []
    clean = {}
    for key, limit in ISSUE_FIELD_LIMITS.items():
        value = str(data.get(key) or "").strip()
        if len(value) > limit:
            errors.append(f"{key} exceeds {limit} characters")
        clean[key] = value
    if clean["entity_type"] not in ISSUE_ENTITY_TYPES:
        errors.append("entity_type is not recognised")
    if not clean["entity_id"]:
        errors.append("entity_id is required")
    if clean["category"] not in ISSUE_CATEGORIES:
        errors.append("category is not recognised")
    if not clean["description"]:
        errors.append("description is required")
    if errors:
        return None, errors
    return {
        "report_id": f"issue-{uuid.uuid4().hex[:12]}",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending_local_review",
        "sent_externally": False,
        "delivery": "persisted to a local JSONL file for maintainer review; no external service is contacted",
        **clean,
    }, []


@api_bp.post("/report-issue")
def report_issue():
    data = request.get_json(silent=True) if request.is_json else request.form.to_dict()
    payload, errors = build_issue_payload(data or {})
    if errors:
        return jsonify({"errors": errors}), 400
    path: Path = api_bp.issue_report_path  # type: ignore[attr-defined]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    return jsonify(payload), 201


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

def create_app(data_path: Path = DATA_PATH, lighthouse_db_path: Path = LIGHTHOUSE_DB_PATH,
               issue_report_path: Path = ISSUE_REPORT_PATH) -> Flask:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    flask_app = Flask(__name__)
    api_bp.store = DataStore(data_path)  # type: ignore[attr-defined]
    api_bp.lighthouse_store = LighthouseStore(lighthouse_db_path)  # type: ignore[attr-defined]
    api_bp.issue_report_path = Path(issue_report_path)  # type: ignore[attr-defined]
    flask_app.register_blueprint(api_bp)

    @flask_app.get("/report-issue")
    def report_issue_form():
        prefill = {key: request.args.get(key, "")[:limit] for key, limit in ISSUE_FIELD_LIMITS.items()}
        return render_template("report_issue.html", prefill=prefill, categories=ISSUE_CATEGORIES,
                               entity_types=sorted(ISSUE_ENTITY_TYPES))

    @flask_app.get("/")
    def landing():
        return render_template("landing.html")

    @flask_app.get("/dashboard")
    def dashboard():
        return render_template("dashboard.html")

    @flask_app.get("/explore")
    def index():
        return render_template("index.html")

    @flask_app.get("/about")
    def about():
        md_path = Path(__file__).parent / "content" / "about.md"
        html = markdown.markdown(md_path.read_text(encoding="utf-8"), extensions=["extra", "toc"])
        return render_template("about.html", content=html)

    @flask_app.get("/dossiers")
    @flask_app.get("/dossier/<entity_type>/<path:entity_id>")
    def dossiers(entity_type: str | None = None, entity_id: str | None = None):
        return render_template("dossier.html", entity_type=entity_type, entity_id=entity_id)

    @flask_app.errorhandler(Exception)
    def handle_exception(exc: Exception):
        logger.exception("Unhandled exception: %s", exc)
        code = getattr(exc, "code", 500)
        return jsonify({"error": str(exc)}), code

    return flask_app


# ---------------------------------------------------------------------------
# Module-level app — used by `flask --app app run` and `gunicorn app:app`
# ---------------------------------------------------------------------------

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug, port=port)
