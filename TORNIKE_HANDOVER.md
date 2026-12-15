# FORRT Lighthouse: vision and handover for Tornike

**Prepared for:** Tornike Tskhirtladze (`@tskhirtladze`)  
**Collaborators:** Flávio Azevedo, Keegan Vaz (`@Keegan-Vaz`), FORRT contributors  
**Handover date:** 9 December 2026  
**Branch:** `codex/tornike-lighthouse-handover`

## The one-sentence vision

Lighthouse should be the **one-stop shop for understanding the rigor and evidential
status** of a DOI, effect, claim, researcher, institution, discipline or field. A
person should be able to begin at any of these levels and move through the connected
evidence: what was claimed, how often and how it was tested, what the results were,
how robust and reproducible the evidence is, what is known about its provenance and
integrity, and where the coverage is incomplete.

Lighthouse is an **evidence observatory**, not a leaderboard and not a machine that
declares researchers or universities trustworthy.

## Why Lighthouse exists

FORRT's earlier Reversals work brought scattered evidence together in a list.
Lighthouse extends that idea into a navigable evidence graph. It consolidates work
already represented in FORRT's Lighthouse map, FLoRA, FReD, ORE and Atlas, and can
connect external evidence sources such as the Metascience Observatory, OpenAlex,
Crossref, Retraction Watch, Altmetric, PubPeer, I4R, BITSS and Evidence Guide.

The aim is not merely to display papers. It is to support connected questions:

1. **DOI/paper:** What effects or claims does this paper contain? Which have been
   replicated, reproduced, reanalysed or challenged? What remains untested?
2. **Effect/claim:** Which original and follow-up studies bear on this claim? Do
   their results converge, diverge, or remain inconclusive?
3. **Researcher:** Which of this person's works are covered? Which claims have been
   tested? What kinds of follow-up evidence exist? The denominator must always be
   visible.
4. **Institution:** Which covered works were affiliated with this institution at
   the time of publication? What is the coverage by field and department? Historical
   affiliations must not be presented as current employment.
5. **Field/portfolio:** Where is replication evidence dense or sparse? Which sources
   overlap? What kinds of evidence or metadata are still missing?

The central interaction is therefore:

```text
DOI -> paper -> claim/effect -> replication or robustness evidence
  |        |          |                    |
  v        v          v                    v
author -> institution -> department -> field/portfolio
```

Every node must be clickable, and every aggregate must be traceable back to records.

## Two views of the same evidence

The product should support two audiences without creating two databases or two
versions of the truth. Working names:

### Guided View

This replaces "basic view". It is the default view for researchers, students,
journalists, policymakers and members of the public who want a comprehensible
answer without first learning metascience terminology.

For an effect, the opening screen should work like a short evidence presentation:

1. **What is the effect?** One plain-language definition and the original source.
2. **Has it been tested again?** Number of independent follow-ups, with clear scope.
3. **What do those tests suggest?** A plain-language pattern such as consistent,
   mixed, not consistent, reversal, or inconclusive—never just a green/red verdict.
4. **How broad is the evidence?** Populations, settings, teams and methodological
   variations represented.
5. **How robust and reproducible is it?** Computational reproductions, reanalyses
   and alternative specifications where available.
6. **Are there important caveats?** Missing coverage, disputes, corrections,
   retractions or source disagreement.
7. **Where does this come from?** A compact source/coverage line and a route to the
   underlying records.

The Guided View can use a compact **evidence portrait** with separate dimensions:

- Tested again
- Outcome pattern
- Breadth and independence
- Robustness/reproducibility
- Transparency/open practices
- Integrity/corrections
- Coverage confidence

These are not averaged into a single universal score. Each dimension can say
"insufficient evidence" or "not indexed". The first screen should provide a useful
answer in seconds and then progressively disclose detail.

### Evidence Workbench

This replaces "geek/nerd view" in the public interface while preserving the idea.
It is for metascientists, evidence curators and technically engaged users. It should
show:

- every source-specific record and source vocabulary;
- paper-level versus claim-level units;
- effect sizes, uncertainty intervals, sample sizes and design metadata;
- forest plots only when estimates are comparable;
- filters for replication type, independence, population, context and year;
- overlap and crosswalk decisions across FLoRA, FReD and the Observatory;
- outcome disagreements without averaging them away;
- identity/affiliation resolution method and confidence;
- transformation versions, snapshot dates and provenance;
- downloadable tables and machine-readable records;
- data-quality, unmapped-value and unresolved-match queues.

The toggle should preserve the current entity and filters, for example:

```text
/effect/facial-feedback?view=guided
/effect/facial-feedback?view=workbench
```

Both views must be generated from the same API response. The Guided View is a
carefully designed interpretation layer; the Evidence Workbench exposes the records
and assumptions behind it. Any summary sentence or visual state in the Guided View
must be explainable in the Workbench.

### Rigor is entity-specific

The dimensions should change with the level of analysis rather than force every
entity into one template:

| Entity | What the Guided View should summarize | What the Workbench should expose |
|---|---|---|
| Effect/claim | Retesting, outcome pattern, breadth, robustness and caveats | Individual studies/claims, estimates, designs, crosswalks and heterogeneity |
| Paper/DOI | Claims made, follow-up evidence, open practices and integrity notices | Claim-level links, estimates, files/registrations, notices and source records |
| Researcher | Covered works, proportion tested, evidence roles and practice coverage | Denominators, work list, authorship/identity resolution and time-varying affiliations |
| Institution | Covered publication-time works, fields and evidence/practice coverage | Work-person-organization links, fields, dates, unresolved affiliations and small-n context |
| Discipline/field | Evidence density, replication gaps and overall outcome patterns | Source overlap, temporal trends, taxonomies, design distributions and downloadable aggregates |

For people, institutions and disciplines, the product describes the evidence
coverage and patterns of the work in Lighthouse. It must not turn incomplete records
into a reputational judgment.

## Product principles

1. **Answer first, provenance always.** Show the clearest warranted answer, then the
   records, source, transformation and retrieval date behind it.
2. **Coverage is not quality.** "No record" means not indexed or not connected; it
   does not mean a failed replication.
3. **Do not add overlapping sources.** FLoRA, FReD and the Metascience Observatory
   can describe the same study relationship. Show source-specific counts and merge
   only through reviewed crosswalks.
4. **No person or institution score.** Avoid rankings and composite reputational
   scores. A single paper "trust score" is also too reductive for the main product.
5. **Serve two audiences from one evidence base.** Default to a plain-language
   Guided View and allow an immediate pivot to the full Evidence Workbench.
6. **Display evidence dimensions separately.** Replication, computational
   reproducibility, robustness, transparency, integrity and attention answer
   different questions.
7. **Keep source language and Lighthouse interpretation distinct.** Store raw source
   values and mappings separately. A mapped category must identify its mapping
   version.
8. **Make uncertainty visible.** Use explicit states: live, partial, source pending,
   not indexed, inconclusive and disputed.
9. **Never invent unmarked facts.** Simulated records are useful for demonstrating
   the future product, but must be visibly labelled, segregated from live counts and
   off by default.
10. **Permit correction.** Every dossier needs a correction/report route, with an
   auditable curation decision rather than silent replacement.
11. **Accessibility is part of the data product.** Charts need tables, keyboard
    navigation and non-colour encodings.

## What exists now

### The Lighthouse foundation on this branch

The commits inherited by this branch establish a working Flask foundation with:

- DOI normalization and DOI URL handling;
- a normalized SQLite evidence graph;
- FLoRA paper-to-paper relationship ingestion;
- FReD claim/effect ingestion;
- Metascience Observatory ingestion and crosswalks;
- OpenAlex enrichment scaffolding for works, people and organizations;
- source-specific denominators and overlap-safe coverage;
- Retraction Watch and Altmetric integration paths;
- author, institution and paper dossier endpoints;
- validation quarantine, correction reporting and provenance fields;
- an initiative-level dashboard and a separately labelled simulation layer.

The current running product remains a foundation. Source coverage, identity
resolution and several external connections are incomplete.

### Keegan's `new-version` branch

Keegan created two valuable prototypes:

- a React/TypeScript beta with paper, author, institution and aggregate views;
- a detailed normalized SQLite schema covering claims, estimates, authorship,
  affiliations, topics, notices, practices, citations, attention and PubPeer.

As audited on 9 December 2026, the latest remote commit is useful design and schema
work but is not buildable from a clean checkout: the beta imports a missing
`beta/web/src/data` contract, and the React UI is not connected to the root SQLite
database. Its department parser checks and runnable database constraint tests pass.
The right next step is to integrate the strongest UI and schema concepts, not to
replace the working foundation blindly.

## The user-facing evidence model

### Paper/DOI dossier

Display:

- canonical DOI, title, venue, date and identifiers;
- authors and publication-time affiliations;
- effects/claims connected to the paper;
- whether the paper is original, replication, reproduction, reanalysis, robustness
  check, critique, meta-analysis or another evidence role;
- each replication/reproduction record, outcome as reported, design, sample and
  estimates when available;
- preregistration, registered-report, data, materials, code and open-access signals;
- corrections, expressions of concern, retractions and post-publication discussion;
- citations and attention as context, explicitly not as rigor;
- coverage status, sources, retrieval date and correction link.

Do not collapse these into one number. A compact evidence profile can summarize the
dimensions while preserving their different meanings.

### Effect/claim dossier

Display:

- a human-readable claim or effect definition;
- discipline/topic taxonomy, including competing labels;
- foundational works and all linked follow-ups;
- a timeline and, where estimates are commensurable, a forest plot;
- source-specific and deduplicated record counts;
- outcome patterns with disagreements retained;
- untested aspects and missing data;
- reviews or syntheses that aggregate the evidence.

Paper-level replication links and within-paper claims are different units and must
not be silently treated as equivalent.

### Researcher dossier

Display only for the covered population:

- works in Lighthouse and the denominator used;
- roles in original and follow-up research;
- number and proportion of covered claims with follow-up evidence;
- outcome distribution without a quality score;
- transparency and openness signals, each with coverage;
- affiliations observed on particular works;
- collaborators and topics as navigation, not prestige indicators.

Identity resolution must expose ORCID/OpenAlex identifiers, method and confidence.

### Institution/department dossier

Display:

- covered works and people linked through publication-time affiliations;
- evidence roles and follow-up coverage by field/department;
- transparency and integrity signals with denominators;
- collaboration and topic navigation;
- data-quality warnings for derived departments and unresolved affiliations.

Institutional records should be alphabetical or filtered, not ranked by a synthetic
rigor score. Comparisons require field, time and coverage context.

### Field and portfolio views

Display:

- source coverage and overlap;
- evidence density by field, year, geography and evidence type;
- original-to-replication flows;
- outcome distributions and unresolved disagreements;
- missing-source and missing-metadata queues;
- downloadable, provenance-preserving tables.

## Target data architecture

SQLite is appropriate for the first public product: it is portable, testable and can
be queried by DuckDB for aggregates. The schema should remain mechanically portable
to PostgreSQL when concurrent curation or scale requires it.

The target is a normalized evidence graph, not a wide dashboard table.

| Entity or relation | Purpose |
|---|---|
| `source_dataset` / `source_snapshot` | Dataset, version, retrieval date and source URL |
| `work` | One canonical scholarly output; DOI optional but unique when present |
| `external_identifier` | DOI, OpenAlex, PMID, OSF and other identifiers without adding columns indefinitely |
| `person` and `person_name_variant` | Resolved author identity plus source-specific names |
| `organization` | Institution, department, funder or other organization |
| `authorship` | Person-work relationship, order and corresponding-author status |
| `raw_affiliation` and `authorship_affiliation` | Source string and resolved publication-time organization |
| `effect` / `claim` | The substantive unit asserted or tested inside a work |
| `evidence_relationship` | Original-follow-up link and evidence role |
| `outcome_observation` | Source-specific verdict, dimension and raw/mapped values |
| `estimate` | Sample size, effect, standard error/CI and p-value tied to a claim/work |
| `practice_signal` | Preregistration, data, materials, code, registered report and access signals |
| `integrity_notice` | Correction, expression of concern, retraction and related notices |
| `postpublication_record` | PubPeer or other structured post-publication discussion metadata |
| `citation_snapshot` | Time-stamped citation counts and, separately, citation links or stances |
| `attention_snapshot` | Altmetric/news/policy/Wikipedia attention, never a rigor measure |
| `crosswalk_candidate` | Proposed equivalence between records, with score and evidence |
| `curation_decision` | Human acceptance/rejection and reason; never filled by an AI automatically |
| `provenance_event` | Source row, import run, transformation/mapping version and timestamp |

Important rules:

- one work per canonical DOI, while allowing works without DOIs;
- facts about a relationship live on the relationship table;
- imported facts are appendable/versioned rather than silently overwritten;
- raw values remain retrievable after mapping;
- automated identity or affiliation matches store method, confidence and review state;
- author/institution/field summaries are derived views, not authoritative stored facts;
- source overlap is explicit, and accepted crosswalks determine deduplication;
- outcome vocabularies are versioned and multidimensional.

## Data sources and intended roles

| Source | Intended contribution | Integration direction |
|---|---|---|
| FORRT Lighthouse / Reversals | Curated named effects, taxonomy, foundational and related papers | Core curated source |
| FLoRA | Original-replication/reproduction pairs and multidimensional outcomes | Loaded into relationship/outcome tables |
| FReD | Claim/effect-level records and numerical estimates | Loaded into claim/estimate tables |
| Metascience Observatory | Replication records, analyses and existing data-ingestor patterns | Crosswalk; reuse infrastructure where appropriate |
| FORRT ORE and Atlas | FORRT taxonomies, educational resources and navigational context | Crosswalk rather than duplicate |
| OpenAlex | Work, author, institution, topic and citation metadata | Scheduled API/snapshot enrichment |
| Crossref | DOI metadata, relations, funders and updates | DOI resolution and metadata verification |
| ORCID | Author identifiers and self-asserted employment | Identity support; preserve source and dates |
| ROR | Canonical institutions, hierarchy, country and coordinates | Organization resolution |
| Retraction Watch via Crossref | Retractions, corrections and expressions of concern | Time-stamped DOI notices |
| Altmetric | News, policy, Wikipedia and public-attention context | Authorized exports; never rigor |
| PubPeer | Post-publication discussion | Prefer structured agreement/API; keep comments distinct from adjudicated findings |
| I4R | Replication studies and outcomes | Partnership/data import |
| BITSS | Reproducibility and transparency initiatives/datasets | Discover public data, then formalize collaboration |
| Evidence Guide | Structured evidence and potential syntheses | Evaluate schema/API and crosswalk |
| OSF/registries | Registrations, data, materials and code | Identifier/link enrichment |
| Unpaywall | Open-access status | Time-stamped access signal |
| statcheck or equivalent | Automated statistical consistency checks | Machine output with version and review state |

The minimum viable product should use openly or collaboratively available records,
demonstrate the value, then approach partners with a concrete missing-data and API
request.

## Ingestion and evidence workflow

Every source adapter should produce the same auditable stages:

```text
acquire snapshot
  -> preserve raw file and retrieval metadata
  -> validate required fields and identifiers
  -> normalize DOI/ORCID/ROR/OpenAlex IDs
  -> load source-specific staging tables
  -> propose work/person/organization/claim crosswalks
  -> apply only reviewed or deterministic matches
  -> compute derived views with versioned rules
  -> publish coverage and data-quality reports
```

An ingestion run should report at least:

- rows acquired, accepted, quarantined and rejected;
- identifiers present, malformed or missing;
- deterministic and probabilistic matches;
- unresolved crosswalk candidates;
- mapped and unmapped outcome values;
- conflicts with existing metadata;
- changed records since the previous snapshot;
- tests and schema version;
- snapshot hash and retrieval date.

No AI should mark its own crosswalk suggestion as a human decision.

## API direction

The frontend should consume a stable API/data contract rather than import invented
objects directly. Minimum endpoints:

```text
GET /api/search?q=
GET /api/work/{doi}
GET /api/claim/{claim_id}
GET /api/effect/{effect_id}
GET /api/person/{person_id}
GET /api/organization/{organization_id}
GET /api/field/{field_id}
GET /api/evidence-relationships?...filters
GET /api/sources
GET /api/coverage
GET /api/provenance/{entity_type}/{entity_id}
POST /api/report-issue
```

Every dossier response should distinguish:

- `entity`: canonical metadata;
- `coverage`: denominator, included sources and missing-source states;
- `evidence`: source-linked records;
- `derived`: explicitly versioned transformations;
- `provenance`: snapshots, record IDs and retrieval dates;
- `warnings`: conflicts, uncertainty and unresolved matches.

The API should also return versioned interpretive summaries used by the Guided View,
including the evidence-portrait state and a plain-language explanation. It must
return the contributing record IDs and rule version so the Workbench can reproduce
the summary.

## Recommended implementation sequence

### Phase 0 — reconcile the codebases

1. Keep this branch's working data/API foundation.
2. Compare Keegan's normalized schema to the foundation table by table.
3. Restore or replace the missing React `src/data` contract with API adapters.
4. Port Keegan's strongest components incrementally behind tested endpoints.

### Phase 1 — trustworthy DOI and evidence flow

1. Complete DOI parsing for pasted DOI URLs, prefixes, punctuation and encoded paths.
2. Establish one canonical work index from Lighthouse, FLoRA and FReD.
3. Make paper -> claim/effect -> evidence relationships navigable.
4. Implement the Guided View and Evidence Workbench as two renderings of one paper
   or effect response.
5. Publish source-specific coverage, provenance and correction routes.

### Phase 2 — identity and organizations

1. Enrich covered works with OpenAlex/Crossref.
2. Resolve authors with OpenAlex plus ORCID; retain ambiguity.
3. Resolve institutions with ROR and publication-time affiliations.
4. Introduce departments only as derived, reviewable matches.

### Phase 3 — additional evidence dimensions

1. Load Retraction Watch notices.
2. Load Altmetric exports as attention context.
3. Add PubPeer, I4R, BITSS and Evidence Guide when data access is ready.
4. Add transparency/practice signals with time-stamped provenance.

### Phase 4 — aggregate views

1. Author, institution, department and field coverage views.
2. Downloadable tables and cross-filtered visualizations.
3. Small-n suppression/context and field/time filters.
4. FORRT community usability testing and corrections workflow.

### Phase 5 — production and partnership layer

1. Scheduled, idempotent imports and regression tests.
2. Public methods, source register and data-quality dashboard.
3. Formal partner feeds/APIs based on documented gaps.
4. Postgres migration only when write concurrency or scale justifies it.

## Definition of a credible MVP

The MVP is credible when a user can paste a real DOI and:

1. reach the correct canonical work;
2. see every connected live FLoRA/FReD/Lighthouse record without double counting;
3. distinguish paper-level relationships from claim-level evidence;
4. pivot to resolved authors and publication-time institutions;
5. see coverage, missing sources and provenance;
6. download the underlying records;
7. report an error;
8. move between the Guided View and Evidence Workbench without losing context;
9. encounter no unlabelled simulated data or unsupported rigor score.

The MVP does not require every external source. It does require honest states for
sources that are not connected.

## Immediate tasks for Tornike

1. Review the product principles and flag any disagreement before changing the data
   contract.
2. Run both this branch and Keegan's `new-version` in separate worktrees.
3. Produce a schema reconciliation: keep, rename, merge or retire each table/field.
4. Define the JSON contract for the paper dossier first, using real FLoRA and FReD
   records.
5. Prototype one effect in both the Guided View and Evidence Workbench using the
   same live response.
6. Connect Keegan's strongest presentation components to that live contract without
   a universal trust score.
7. Add fixtures for DOI URL parsing, missing DOI, conflicting source outcomes and
   overlapping Observatory/FLoRA/FReD records.
8. Document the first unresolved data or product decisions in a GitHub issue rather
   than embedding assumptions in code.

## Decisions that need collaborative agreement

- What is the canonical level for an "effect" versus a FReD claim?
- Which outcome vocabulary should the public UI use, and which source terms remain
  visible beside it?
- Which crosswalks can be deterministic, and which require human review?
- What constitutes a current versus historical institutional affiliation?
- Which denominators are meaningful for author and institution coverage?
- When are estimates sufficiently comparable for a forest plot or synthesis?
- What minimum coverage permits an aggregate visualization?
- Which PubPeer information can be represented responsibly and structurally?
- Which data should update live and which should be released as versioned snapshots?
- Should the frontend remain server-rendered, use React incrementally, or move fully
  to a client application after the API contract stabilizes?

## Local orientation

Run the inherited Flask foundation:

```powershell
uv sync
uv run flask --app app run --host 127.0.0.1 --port 8080
```

Then open `http://127.0.0.1:8080`.

Useful files:

- `README.md`: current application setup and data flow;
- `MVP_FOUNDATION.md`: initial evidence-graph implementation notes;
- `lighthouse_data.py`: current SQLite schema and read models;
- `build_lighthouse_mvp.py`: source imports;
- `lighthouse_crosswalk.py`: crosswalk logic;
- `lighthouse_validation.py`: validation and quarantine;
- `tests/`: executable data and product expectations;
- this document: intended destination and guardrails.

## Collaboration expectation

This handover is an invitation to improve the model, not a frozen specification.
Please make contested assumptions visible, preserve provenance, and prefer a small
end-to-end slice of real evidence over a large dashboard of ambiguous aggregates.
The goal is that Keegan, Tornike and the wider FORRT community can see the same
records, understand how they were joined, and improve them together.

