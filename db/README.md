# Lighthouse database

One SQLite database, `data/lighthouse.db`, serves **both** the current Flask site and
the beta. The schema is in third normal form (3NF) and lives in
[`schema.sql`](schema.sql). Every table, column and view is described in
[`STRUCTURE.md`](STRUCTURE.md).

```sh
python db/build.py                   # Lighthouse, plus FLoRA and FReD when their folders sit next to this repo
python db/build.py --lighthouse-only # what Render builds: the Lighthouse sheet only
python db/test_db.py                 # constraints, round trip, completeness and erasure tests
python db/erase.py --help            # remove an entry for compliance reasons (see below)
```

`build.py` prefers the published releases in `data/raw/` (`flora.csv`, `fred.csv`), which
`build_lighthouse_mvp.py` downloads: they are newer and carry stable ids. Otherwise it uses
`../flora-explorer/data/flora.csv` and `../FReD-data/output/FReD.xlsx`. FLoRA's
`outcome_vocabulary.json` always comes from `../flora-explorer/data/`. Override the paths with
`--flora`, `--fred` and `--flora-dir`. Nothing in those repositories is modified.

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
| **Every column depends on the whole key.** | A source's URL and licence belong to `source`; only version and retrieval date belong to `source_dataset`. Counts that several providers can report have the provider in their key. |
| **Lists are rows.** | Author lists arrive as JSON and tags as comma-separated text. They are stored in `byline_author` and `claim_keyword`, one value per row. |
| **Institutions and departments form one tree.** | An affiliation points at the most specific organisation known. A row without a parent is an institution; any other is a department, so no column repeats that. Attributes only institutions have (ROR, country, coordinates) are in the `institution` subtype table. |
| **Derived values are views, not columns.** | First/middle/last author (`v_authorship`), retraction status (`v_work_integrity`), replication record (`v_work_replication`), author overlap in percent (`v_author_overlap`), taxonomy paths (`v_effect`). Open access follows from `oa_status`. The trust score and the X-ray statistics are computed from these. |
| **Machine output records its method.** | `raw_affiliation_match` (department parser), `citation_stance`, `pubpeer_comment_coding` and `stat_check` all store the method or version that produced them, and are kept apart from source facts. |
| **Identifiers are unique but optional.** | DOI, ORCID, ROR and OpenAlex IDs are `UNIQUE`, but nullable. 30 of the current papers have no valid DOI. |
| **Provenance.** | Every imported row is a `source_record`, keyed by the source's own id. Pairs, verdicts, findings and effect–paper links point to the records that report them, so one fact can have several sources. |

Rules a `CHECK` constraint cannot express are triggers:
- a department sits under an institution
- department slugs are unique within each institution
- an effect's clusters belong to its own discipline
- a finding can only be tested by a replication pair whose original is the finding's own paper
- an estimate is reported either in the finding's paper or in one of its replications
- a record's estimates belong to the finding and the pair that record reports

## FLoRA and FReD in the same database

The database is meant to serve FLoRA as well as Lighthouse. To test whether that
works, the build loads FLoRA's published snapshot and the FReD workbook beside the
Lighthouse sheet.

| Level | Table | From |
|---|---|---|
| Paper pair (original → replication or reproduction) | `replication_link`, one row per pair and kind | FLoRA |
| Which records report the pair | `replication_link_source` | FLoRA, FReD |
| Verdict per record and dimension (replication, computational, robustness) | `replication_outcome`, coded against FLoRA's vocabulary; `v_replication_outcome` shows one per pair | FLoRA |
| Finding inside the original paper | `claim`, `claim_keyword` | FReD |
| Verdict per finding and record | `claim_replication` | FReD |
| Sample size, effect size, p-value | `estimate`, linked through `claim_replication_estimate`; `v_estimate` says whether it is the original or a replication | FReD |

Decisions:
- **FLoRA's single `outcome` column is not stored.** FLoRA derives it from the
  per-dimension verdicts, and `v_work_replication` derives it again here.
- **Free-text verdicts go through `outcome_alias`.** "Replicated", "success" and
  "successful" all become one code. A value outside FLoRA's vocabulary gets FLoRA's own
  `unrecognised` code and its raw text is kept. Today that is `cannot_be_determined`, on 4
  FLoRA rows; FLoRA should decide which category it belongs to.
- **Disagreements are kept.** If two records give one pair or finding different verdicts,
  both are stored.
- **An estimate is stored once**, even when several records compare against it.
- **No source value is dropped.** Whatever has no column, cannot be parsed, or lost to a
  better source goes to `source_value`, under its record and original column name. The
  exceptions are FLoRA's hash columns, the author overlap percentage, which is derived, and
  abstracts, which are copyrighted.
- **Each work exists once across all sources.** A work is matched by DOI, then by title
  and year, then by URL. If sources disagree on a title, the higher-ranked source wins
  (Lighthouse sheet, then FReD, then FLoRA), with these exceptions:
  - a real title replaces an author–year label ("Pashler 2021") or a pasted reference;
  - a longer title replaces one cut off at the colon;
  - a garbled title is repaired.
  Titles that look like a different paper are reported, not merged. `TitleMergeRules`
  in `test_db.py` pins this behaviour.

Fit on the current files (`data/db_build_report.md` has the full lists):
- 138 of 432 effects have a foundational paper with replication evidence.
- 234 of 1,311 Lighthouse papers appear in a replication pair.
- Of the 106 original → replication pairs Lighthouse names, 75 are in FLoRA and 31 are
  not. Those 31 are candidates for FLoRA, or Lighthouse errors.
- No paper is foundational in Lighthouse but only a replication in FLoRA.
- On 708 pairs both FLoRA and FReD give a verdict: 642 agree, 20 are mixed but
  consistent, and 46 disagree and need review.
- The merge improved 114 titles or years. Two sheet titles name a different paper than
  their DOI; the build report lists them.
- 289 FReD pairs are not in FLoRA.

The production build (`--lighthouse-only`) is unaffected: all 558 API responses of the
current site are identical to before. A full build changes only the
improved titles, plus 2 years, on 131 effect pages.

### Adding the APIs

`load_flora()` and `load_fred()` take a list of row dictionaries, not a file. An API client
only has to return rows with the same column names; matching, provenance, leftovers and
the suppression list then apply unchanged.

## Ingesting other sources

```sh
python db/ingest.py list             # every source, its licence and whether it may be used
python db/ingest.py plan             # how many requests a full run would send
python db/ingest.py fetch openalex   # or crossref, datacite, ror, pageviews, all
python db/build.py                   # loads whatever has been fetched
```

Nothing is fetched unless someone runs `fetch`. Builds, deployments and page requests never do.

1. **Licence check.** `source_register.json` records each source's licence, terms and credit
   line. Only sources marked `open` can be fetched or loaded; anything else stops with the reason.
2. **Fetch.** Answers go to `data/raw/<source>.jsonl`. A run that stops can be resumed, and
   `--refresh` starts over. Each source is asked only for papers the earlier ones did not know.
3. **Build.** The loaders fill empty fields only. Titles, years and curated values are not
   overwritten. Erased papers and people are skipped.

| Variable | Use |
|---|---|
| `OPENALEX_API_KEY` | Free key from OpenAlex. Without one the daily allowance is small |
| `LIGHTHOUSE_CONTACT` | A project page or address sent with each request. Required for Wikimedia pageviews, optional elsewhere |

To add a source: check its terms, add it to the register, then write a fetcher in `ingest.py`
and a loader in `load_enrichment.py`. Draft emails for sources that need permission are in
[`PERMISSION_REQUESTS.md`](../PERMISSION_REQUESTS.md).

Still the project's responsibility:
- **Privacy.** OpenAlex, FLoRA and FReD contain names, ORCID iDs and affiliations. These are
  personal data even when public. Before author pages go live, the project needs a documented
  legal basis, a privacy notice and a contact for objections.
- **Credit.** CC BY sources must be credited on the site. `source.attribution` holds the text.
- **Abstracts.** They belong to publishers or authors, so they are neither requested nor stored.

## Erasing an entry

```sh
python db/erase.py work 10.1234/abcd                      # shows what would go
python db/erase.py work 10.1234/abcd --apply --reason "Publisher request" --reference CASE-12
python db/erase.py author --name "Jane Doe" --name "J. Doe" --orcid 0000-0000-0000-0000
python db/erase.py record FReD fe01188
python db/erase.py effect elderly_priming
```

| Kind | What goes |
|---|---|
| `work` | The paper, every source row about it, and the findings and estimates only those rows supported |
| `author` | The name and ORCID in every byline, and all formatted references of the papers concerned. The papers stay; the position remains as an unnamed author |
| `record` | One FLoRA or FReD row, and whatever only it supported |
| `effect` | A Lighthouse effect, its links, and papers nothing else uses |

With `--apply`, the database file is also overwritten and compacted, so the content cannot
be recovered from it. Afterwards:

1. **Commit `db/suppressions.json`.** Every build reads it and skips the erased entries.
   Without it, the next deployment imports them again.
2. **Restart the site**, which holds its data in memory.
3. **Review what the command lists.** Fetched files in `data/raw/*.jsonl` are cleaned too. It names similar author names, free text such as
   abstracts and quotes that still mention the entry, and other files that contain it. It
   changes none of those.

Limits:
- The suppression list holds hashes, not names. A hash hides a name from readers, but
  someone who already suspects a name or DOI can test it. Keep personal data out of
  `--reason` and `--reference`.
- It does not reach the Lighthouse sheet, the FLoRA and FReD sources, backups, git history
  or earlier downloads. Upstream sources need their own request.
- It does not reach `data/lighthouse_mvp.sqlite`, which serves the dashboard and dossiers.
  That database is built separately and has its own append-only tables.

## What fills each table

| Tables | Source (see the beta plan's data sources section) | Status |
|---|---|---|
| `research_field`, `discipline`, `subdiscipline`, `cluster`, `effect`, `effect_cluster` | Lighthouse sheet | **Loaded** |
| `source`, `source_dataset`, `source_record`, `source_value` | Every import | **Loaded** (6,798 records) |
| `work`, `work_reference`, `effect_work`, `effect_work_source` | Lighthouse sheet, FLoRA, FReD; later enriched from Crossref and OpenAlex | **Loaded** (6,604 works, 1,311 of them from the sheet) |
| `wikipedia_article`, `effect_wikipedia` | Lighthouse sheet; Wikimedia API | **Loaded** |
| `integrity_notice`, `notice_publication` | Retraction Watch via Crossref, which covers retractions, corrections and expressions of concern | **Loaded** (all notice types, for every covered paper) |
| `outcome_dimension`, `outcome_category`, `outcome_alias` | FLoRA's `outcome_vocabulary.json` | **Loaded** |
| `replication_link`, `replication_link_source`, `replication_outcome` | FLoRA and FReD | **Loaded** (3,238 pairs) |
| `claim`, `keyword`, `claim_keyword`, `claim_replication`, `claim_replication_estimate`, `estimate`, `estimate_type` | FReD | **Loaded** (1,806 findings, 4,200 estimates) |
| `replication_link_review` | FLoRA's candidate-review workflow | Table ready; not loaded |
| `byline_author`, `venue` | FLoRA and FReD author and journal text, until OpenAlex replaces them | **Loaded** |
| `replicability_prediction` | SCORE (COS, OSF) | Loader next |
| `work_practice`, `work_practice_evidence` | FReD preregistration links (loaded, 306 papers); Registered Reports list, OSF Registries, Unpaywall, full-text detection | Partly loaded |
| `author`, `author_name_variant`, `authorship`, `credit_role` | OpenAlex, ORCID | Pipeline ready, not fetched; `credit_role` planned |
| `organisation`, `institution`, `department`, `country` | ROR; departments derived from `raw_affiliation` | Pipeline ready, not fetched; `department` planned |
| `wikipedia_pageview` | Wikimedia | Pipeline ready, not fetched |
| `raw_affiliation`, `authorship_affiliation`, `raw_affiliation_institution`, `raw_affiliation_match` | OpenAlex raw affiliation strings, plus the parser in `beta/web/src/lib/departments.ts` | Planned |
| `author_affiliation` | ORCID employment records | Planned |
| `venue`, `publisher`, `topic*`, `work_topic`, `work_citation_count`, `work_citation_total`, `citation` | OpenAlex | Pipeline ready, not fetched |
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
