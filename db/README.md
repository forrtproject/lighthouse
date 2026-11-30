# Lighthouse database

One SQLite database, `data/lighthouse.db`, serves **both** the current Flask site and
the beta. The schema is in third normal form (3NF) and lives in
[`schema.sql`](schema.sql).

```sh
python db/build.py                   # Lighthouse, plus FLoRA and FReD when their folders sit next to this repo
python db/build.py --lighthouse-only # what Render builds: the Lighthouse sheet only
python db/test_db.py                 # constraint tests, round trip against the current data, FLoRA fit test
```

`build.py` looks for `../flora-explorer/data/` (`flora.csv`, `outcome_vocabulary.json`,
`flora_meta.json`) and `../FReD-data/output/FReD.xlsx`. You can override either path with
`--flora-dir` and `--fred`. Nothing in those repositories is modified, and FLoRA's own
pipelines keep running as they do now.

## Why SQLite, and why one database

- **No server.** The site and the beta API read the same file. It ships with
  Python, and in production it is opened read-only.
- **Real integrity:** `STRICT` tables, foreign keys, `CHECK` constraints and
  triggers. This needs SQLite 3.37 or newer; Python 3.12+ bundles 3.45+.
- **Analytics without a second database.** DuckDB can query the file directly with
  `ATTACH 'data/lighthouse.db' (TYPE sqlite)`, so heavy aggregation for the Explore
  page needs no copy.
- **A later move to Postgres is mechanical.** The DDL uses standard types and
  constraints. Only `STRICT`, `WITHOUT ROWID` and the trigger syntax need small
  edits.

## How the schema is normalised

| Rule | Where it shows |
|---|---|
| **Each fact is stored once, about the thing it describes.** | Title, year, DOI and retractions describe a **work** and are stored once. The old data repeated them on every effect–paper row, and that repetition produced 84 DOIs with conflicting titles or years. |
| **Facts about a relationship live on the link table.** | A paper's role for an effect (foundational, critique…), the curator's summary and the display order are all on `effect_work`. The relevance of a Wikipedia article is on `effect_wikipedia`. |
| **No transitive dependencies.** | `effect` stores only its sub-discipline. Discipline and field follow from it through `subdiscipline` → `discipline` → `research_field`. Publisher hangs off `venue`, not `work`. The OpenAlex topic hierarchy is four tables. |
| **Institutions and departments form one tree.** | An affiliation points at the most specific organisation known: a department, or the institution itself. Storing both would make the institution depend on the department. Attributes only institutions have (ROR, country, coordinates) are in the `institution` subtype table. |
| **Derived values are views, not columns.** | First/middle/last author (`v_authorship`), retraction status (`v_work_integrity`), replication record (`v_work_replication`), taxonomy paths (`v_effect`). The trust score and the X-ray statistics are computed from these. |
| **Machine output records its method.** | `raw_affiliation_match` (department parser), `citation_stance`, `pubpeer_comment_coding` and `stat_check` all store the method or version that produced them, and are kept apart from source facts. |
| **Identifiers are unique but optional.** | DOI, ORCID, ROR and OpenAlex IDs are `UNIQUE`, but nullable. 30 of the current papers have no valid DOI. |
| **Provenance.** | Imported facts can point to `source_dataset`: name, version, licence and retrieval date. |

Rules a `CHECK` constraint cannot express are triggers:
- a department sits under an institution
- department slugs are unique within each institution
- an effect's clusters belong to its own discipline
- a finding can only be tested by a replication pair whose original is the finding's own paper
- an estimate is reported either in the finding's paper or in one of its replications

## FLoRA and FReD in the same database

The database is meant to serve FLoRA as well as Lighthouse. To test whether that
works, the build loads FLoRA's published snapshot and the FReD workbook beside the
Lighthouse sheet.

| Level | Table | From |
|---|---|---|
| Paper pair (original → replication or reproduction) | `replication_link`, one row per pair and kind | FLoRA |
| Verdict per dimension (replication, computational, robustness) | `replication_outcome`, coded against FLoRA's vocabulary | FLoRA |
| Finding inside the original paper | `claim` | FReD |
| Verdict per finding and pair | `claim_replication` | FReD |
| Sample size, effect size, CI, p-value | `estimate`; `v_estimate` says whether it is the original or a replication | FReD |

Decisions:
- **FLoRA's single `outcome` column is not stored.** FLoRA derives it from the
  per-dimension verdicts, and `v_work_replication` derives it again here.
- **Free-text verdicts go through `outcome_alias`.** "Replicated", "success" and
  "successful" all become one code. The current files have no unmapped values.
- **Each work exists once across all sources.** A work is matched by DOI, then by title
  and year, then by URL. If sources disagree on a title, the higher-ranked source wins
  (Lighthouse sheet, then FReD, then FLoRA), with these exceptions:
  - a real title replaces an author–year label ("Pashler 2021") or a pasted reference;
  - a longer title replaces one cut off at the colon;
  - a garbled title is repaired.
  Titles that look like a different paper are reported, not merged. `TitleMergeRules`
  in `test_db.py` pins this behaviour.

Fit on the current files (`data/db_build_report.md` has the full lists):
- 129 of 432 effects have a foundational paper with replication evidence.
- 210 of 1,311 Lighthouse papers appear in a replication pair.
- Of the 106 original → replication pairs Lighthouse names, 75 are in FLoRA and 31 are
  not. Those 31 are candidates for FLoRA, or Lighthouse errors.
- No paper is foundational in Lighthouse but only a replication in FLoRA.
- On 702 pairs both FLoRA and FReD give a verdict: 649 agree, 14 are mixed but
  consistent, and 39 disagree and need review.
- The merge fixed 101 titles. One sheet title names a different paper than its DOI
  (`10.1111/1467-9280.00111`).
- 154 FReD pairs are not in FLoRA. The local `FReD.xlsx` is older than FLoRA's snapshot.

The production build (`--lighthouse-only`) is unaffected: all 558 API responses of the
current site are identical to before. A full build changes only the
improved titles, plus 2 years, on 124 effect pages.

## What fills each table

| Tables | Source (see the beta plan's data sources section) | Status |
|---|---|---|
| `research_field`, `discipline`, `subdiscipline`, `cluster`, `effect`, `effect_cluster` | Lighthouse sheet | **Loaded** |
| `work`, `effect_work` | Lighthouse sheet; later enriched from Crossref and OpenAlex | **Loaded** (1,311 works) |
| `wikipedia_article`, `effect_wikipedia` | Lighthouse sheet; Wikimedia API | **Loaded** |
| `integrity_notice` | Retraction Watch via Crossref, which covers retractions, corrections and expressions of concern | **Loaded** (retractions on Lighthouse papers) |
| `outcome_dimension`, `outcome_category`, `outcome_alias` | FLoRA's `outcome_vocabulary.json` | **Loaded** |
| `replication_link`, `replication_outcome` | FLoRA (`flora.csv`) | **Loaded** (3,031 pairs) |
| `claim`, `claim_replication`, `estimate`, `estimate_type` | FReD (`FReD.xlsx`) | **Loaded** (1,787 findings, 4,303 estimates) |
| `replication_link_review` | FLoRA's candidate-review workflow | Table ready; not loaded |
| `work_byline`, `venue` | FLoRA and FReD author and journal text, until OpenAlex replaces them | **Loaded** |
| `replicability_prediction` | SCORE (COS, OSF) | Loader next |
| `work_practice` | FReD preregistration links (loaded, 292); Registered Reports list, OSF Registries, Unpaywall, full-text detection | Partly loaded |
| `author`, `author_name_variant`, `authorship`, `credit_role` | OpenAlex, ORCID | Planned |
| `organisation`, `institution`, `department`, `country` | ROR; departments derived from `raw_affiliation` | Planned |
| `raw_affiliation`, `authorship_affiliation`, `raw_affiliation_match` | OpenAlex raw affiliation strings, plus the parser in `beta/web/src/lib/departments.ts` | Planned |
| `author_affiliation` | ORCID employment records | Planned |
| `venue`, `publisher`, `topic*`, `work_topic`, `work_citation_count`, `citation` | OpenAlex | Planned |
| `citation_stance` | scite (licensed), or our classifier on Semantic Scholar citation contexts | Decision pending |
| `attention_count` | Altmetric researcher access, Wikimedia | Decision pending |
| `pubpeer_comment*` | PubPeer, by data agreement; coding by us | Decision pending |
| `stat_check` | statcheck on open-access full text | Planned |

## Beta screens and the tables behind them

| Beta type (`beta/web/src/data/types.ts`) | Tables |
|---|---|
| `Paper` | `work`, `venue`, `authorship`, `work_topic`, `work_practice`, `integrity_notice`, `replication_link`, `replication_outcome`, `claim`, `estimate`, `stat_check`, `work_citation_count`, `citation_stance`, `attention_count`, `replicability_prediction`, `pubpeer_comment*`, `effect_work` |
| `Replication`, `Reproduction` | `v_work_replication`, `claim_replication`, `v_estimate` (+ `work_practice` of the replicating work) |
| `Commentary` | `effect_work` (role `critique`, `meta_analysis` or `commentary`) |
| `Author`, `AuthorProfile`, `AuthorWork` | `author`, `author_name_variant`, `author_affiliation`, `authorship`, `v_authorship` |
| `Institution`, `InstitutionProfile`, `Researcher` | `organisation`, `institution`, `department`, `author_affiliation`, `v_organisation` |
| Department derivation panel | `raw_affiliation`, `raw_affiliation_match` |
| Explore aggregates | Views over the above, grouped by `institution.country_iso2`, topic and year |

## The current site

`app.py` reads the `v_classic_*` views, which return exactly the record shape the
site used before. Compared with the old `data.json` loading, all 558 API responses
were checked:
- 402 are identical.
- 156 effect pages differ, every one through a documented clean-up:
  - DOIs written in normalised form
  - one title or year for a DOI that had several
  - duplicate rows merged
  - empty Wikipedia placeholders removed

## Data-quality report

Each build writes `data/db_build_report.md`, which lists:
- every work whose rows disagreed on title or year
- works with no valid DOI
- duplicate rows whose summaries differed: 17 today, which may be different papers
  sharing a wrongly entered DOI
- Wikipedia rows with no URL, including 2 marked as relevant

These need fixing in the Lighthouse sheet, which remains the source of truth for
curated data.
