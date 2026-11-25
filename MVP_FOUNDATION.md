# Lighthouse multilevel MVP foundation

This branch adds an independently testable DOI → author → institution slice alongside the existing
effect map, plus an explicit FLoRA ↔ FReD ↔ Observatory crosswalk with source-neutral validation,
quarantine, and immutable decision history.

## Build the database

```powershell
.\.venv\Scripts\python.exe build_lighthouse_mvp.py --refresh        # download sources, then build
.\.venv\Scripts\python.exe build_lighthouse_mvp.py --skip-openalex  # fully local rebuild from cached CSVs
```

The command uses the public FLoRA release (all 2,918 relationships by default; `--limit N` for a
sample), the pinned FReD 2026.11.2 Zenodo release (2,175 permanent `effect_uid` rows), and the
Metascience Observatory snapshot `replications_database_2026_11_05_180641.csv` (8,883 rows). It
then:

1. records each source's version, SHA-256, and row count in `source_snapshots`;
2. runs the source-neutral validation rules on every imported row (`validation_events`);
3. builds the crosswalk (`crosswalk_links`) and opens quarantine records for anything unresolved;
4. replays local reviewer decisions from `data/review/decisions.jsonl` (if present);
5. writes `data/reports/fred_upstream_crosswalk.csv` (one row per `fred:N` Observatory record) and
   `data/reports/crosswalk_summary.json`;
6. enriches up to 100 DOIs with OpenAlex (`--openalex-limit 0` only with an API key/snapshot).

Everything under `data/` is generated and git-ignored, including databases, reports, the review
ledger, and locally saved issue reports.

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

| Route | Purpose |
|---|---|
| `/dossiers`, `/dossier/paper/<DOI>`, `/dossier/author/<id>`, `/dossier/institution/<id>` | Dossier pages |
| `GET /api/dossier/{paper,author,institution}/<id>` | Dossier JSON including `coverage` |
| `GET /api/crosswalk/summary` | Links by method/status, upstream-ID validation, snapshots, quarantine queue, findings |
| `GET /api/crosswalk/links?status=&method=&record_id=&limit=&offset=` | Crosswalk links with evidence (review queue) |
| `GET /api/decisions/<crosswalk_link or quarantine_record>/<id>` | Immutable decision history |
| `GET /api/validation/<entity_id>` | Validation events for a record |
| `GET /report-issue?entity_type=&entity_id=&field=&value=&source=&category=` | Prefilled data-issue form |
| `POST /api/report-issue` (JSON or form) | Saves to `data/issue_reports/issue_reports.jsonl`; returns the payload with `sent_externally: false` |

The issue route never contacts an external service. Reports are local, git-ignored, and await
maintainer review.

## Tests and checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m py_compile app.py build_lighthouse_mvp.py lighthouse_data.py lighthouse_validation.py lighthouse_crosswalk.py
node --check static\js\dossier.js; node --check static\js\report_issue.js
```

`tests/test_crosswalk.py` covers: permanent-ID resolution (legacy `fred:N` → `effect_uid`),
deterministic link IDs across rebuilds, DOI disagreement and missing-ID quarantine, DOI-pair
candidates never auto-accepting, one-to-many and many-to-many links, multi-lab non-deduplication,
exclusion of quarantined links and validation-rejected records from unique counts, append-only
history and status guards, review-ledger replay, and the dossier, crosswalk, and report-issue APIs.

## Crosswalk contract

`crosswalk_links` is many-to-many. There is no uniqueness constraint on either endpoint.

| Column | Meaning |
|---|---|
| `left_type/left_id`, `right_type/right_id` | `flora_relationship` (`FLORA-*`), `fred_effect` (permanent `effect_uid`), `observatory_record` (`observatory:<snapshot>:<row>`) |
| `link_kind` | `same_effect` (identity of effect-level records) or `part_of` (effect-level record inside a FLoRA paper-pair relationship) |
| `method` | `upstream_effect_id+doi_pair`, `candidate:doi_pair+features`, `doi_pair_containment` |
| `confidence` | 0–1. Accepted upstream links use 0.99. Candidates are capped at 0.6 × feature score. |
| `status` | `accepted`, `quarantined`, or `rejected`. This column is a materialised copy of the latest decision. |
| `reason`, `evidence` | Machine-readable reason plus JSON evidence (DOIs on both sides, agreement flags, hints, feature scores) |
| `flora_version`, `fred_release`, `observatory_snapshot`, `run_id` | Versions the link was computed against |

`link_id` is a SHA-256 of the endpoints, kind, method, and source versions. It is stable across
rebuilds of the same inputs, so reviewer decisions can be replayed.

### Rules

- **Upstream IDs.** `fred:N` is FReD's release-specific legacy `effect_id`, not the permanent
  `effect_uid`. A link is auto-accepted only if `N` resolves to exactly one effect in FReD
  2026.11.2 **and** the normalised original and report DOIs agree on both sides. Every other case
  is quarantined. That covers DOI disagreement on either side, an ID missing from the release, an
  ambiguous ID, and an unrecognised namespace. Disagreements carry diagnostic hints such as
  `probable_url_encoding_artifact`. Hints are evidence for reviewers and never resolve a link.
- **Candidates.** A record without an accepted upstream link gets up to five ranked candidates
  among FReD effects that share its DOI pair. Ranking uses description-token Jaccard plus N and
  effect-size equality. Candidates are **always quarantined**. A DOI pair plus heuristics is not
  independent justification, and multi-lab or multi-effect papers legitimately share one pair.
- **Containment.** A FLoRA relationship is defined by its paper pair. An effect-level record is
  therefore `part_of` the relationship with the same DOI pair. The link is accepted only when
  exactly one FLoRA relationship carries that pair. It is quarantined when several do (for
  example, replication and reproduction rows). Containment never merges effect-level records.
- Only reviewer decisions can move a quarantined link to accepted or rejected (`review_link`, or
  the ledger replay). Each decision requires an actor and a rationale.

### Reviewer ledger

`data/review/decisions.jsonl` holds one JSON object per line:
`{"link_id": "xw-…", "decision": "accept"|"reject", "actor": "…", "rationale": "…"}`. A
decision whose link no longer exists becomes an `orphaned_review_decision` validation event. It is
never dropped silently. Malformed decisions, or entries without a non-empty actor and rationale,
become `invalid_review_decision` findings and leave the link quarantined; they never default to
rejection.

## Validation, quarantine and decision history

Severity follows the Observatory ingestor's concepts. The rule set is source-neutral: each source
maps onto one neutral record (`lighthouse_validation.FIELD_MAPS`).

- `reject` is impossible or unusable: a missing permanent ID, an original DOI equal to the report
  DOI, p outside [0, 1], or n ≤ 0. The record stays in the raw tables and stays visible, but a
  `quarantine_records` row opens and the record is **excluded from unique counts**.
- `flag` is suspicious but counted: non-DOI identifiers, p = 0, non-numeric n or p, year out of
  range, a report that predates its original, or an upstream-ID problem.
- `info` is an expected oddity: a missing DOI side or a vocabulary variant such as
  `validated = partially`.

`validation_events` and `decision_history` are append-only, enforced by SQLite triggers. Crosswalk
links and quarantine records cannot be deleted. Link evidence columns are immutable. A status
change is refused unless it equals the latest `decision_history` entry for that subject.

## Dossier coverage contract

Paper, author, and institution dossiers all return `coverage`, computed by the same function over
the dossier's set of works:

- `source_counts` holds raw per-source counts, with `source_counts_are_additive: false`. No
  endpoint returns a cross-source sum.
- `unique_effect_level_units` holds the connected components of non-excluded FReD and Observatory
  records over **accepted** `same_effect` links, with a composition breakdown (`fred_only`,
  `fred_and_observatory`, `observatory_only`). `range_if_unresolved_candidates_resolved` is
  `[count − Observatory-only records with a candidate, count]`.
- `relationship_level` reports how many FLoRA relationships have effect-level records. It is never
  added to effect counts.
- `unresolved`, `excluded`, `missing`, and `validation_findings` describe what is not merged and
  why.
- `warnings` always contains the overlap warning and the no-ranking warning.

Raw relationships, effects, and Observatory rows are still listed. Each one is annotated with its
`crosswalk` links and `quarantine` records.

## Results on the pinned inputs (2026-11-25 build)

| `fred:N` upstream IDs | Count |
|---|---|
| Total Observatory rows with `fred:N` | 828 |
| Accepted (unique in 2026.11.2, both DOIs agree) | 671 |
| Quarantined: both DOIs disagree | 146 |
| Quarantined: report DOI disagrees | 10 |
| Quarantined: original DOI disagrees (`10.1177/2f…` URL-encoding artifact in FReD) | 1 |
| ID missing or ambiguous in the release | 0 |

The other link families produce:

- 2,009 quarantined candidate links over 800 Observatory records.
- 4,703 accepted and 34 quarantined containment links.
- 6 validation rejects, all in the Observatory: 5 self-pair DOIs and 1 with `replication_n = 0`.

Feature calibration on the 671 accepted links gives a median score of 1.0, with 86% scoring
≥ 0.8. Of the 157 quarantined upstream rows:

- 108 have a unique top candidate scoring ≥ 0.8.
- 24 have a tied top score.
- 11 have only low-scoring candidates.
- 14 have no DOI-pair candidate.

The 146 rows where both DOIs disagree are consistent with legacy `effect_id` numbering having
shifted between the FReD version the Observatory imported and 2026.11.2.

## Scope and limitations

- This is a vertical slice, not the production database migration. SQLite is used locally;
  production should follow the FLoRA PostgreSQL identity and versioning pattern.
- Only 671 of 828 upstream links are accepted. The rest wait for review, so unique counts are
  upper bounds where candidates exist. Use the reported range.
- Observatory rows without an upstream ID (8,055) are matched only as quarantined candidates.
  Rows whose DOI pair is absent from FReD stay Observatory-only units. Some of them may still
  duplicate FLoRA- or FReD-derived evidence recorded under different DOIs.
- DOI normalisation is deliberately strict: it lowercases and strips the resolver prefix. Variants
  such as URL-encoded slashes are surfaced as hints, not fixed.
- If OpenAlex returns a canonical DOI different from the DOI requested, the response is not allowed
  to create an unlinked work or silently establish an alias; that alias needs explicit review.
- Containment relies on FLoRA's DOI pairs. 149 FLoRA rows lack a DOI side and cannot receive
  containment links.
- Author and institution coverage depends on OpenAlex enrichment, which is capped at 100 DOIs by
  default. These dossiers describe imported records only and must not be used to rank or evaluate
  people or institutions.
- FReD source-reported outcomes remain source fields; no harmonised success label is created.
- Citation counts and future Altmetric data are contextual attention measures, not rigor measures.
- Work-time affiliations are preserved; current affiliations must not be projected backward.
- Reviewer identity in the ledger is free text. A production review queue needs authenticated
  reviewers.
