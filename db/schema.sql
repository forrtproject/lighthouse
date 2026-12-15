-- ════════════════════════════════════════════════════════════════════════════
-- Lighthouse database: one SQLite database for the current site and the beta.
-- Third normal form. See db/README.md for the design and the 3NF reasoning.
--
-- Conventions
--   • Surrogate INTEGER keys. Natural identifiers (DOI, ORCID, ROR, OpenAlex)
--     are UNIQUE but nullable: real records often lack them.
--   • Facts about a relationship live on the link table, not on either side.
--   • Small closed vocabularies are CHECK constraints; open ones are tables.
--   • Derived values are views, not columns. Stored machine output (parsers,
--     classifiers) records the method/version that produced it.
--   • Every imported row is a source_record; erasing one removes what only it supported.
--   • Run with PRAGMA foreign_keys = ON (db/build.py does).
-- ════════════════════════════════════════════════════════════════════════════

PRAGMA foreign_keys = ON;

-- ── Provenance ──────────────────────────────────────────────────────────────

CREATE TABLE source (
  source_id         INTEGER PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE,       -- e.g. 'Lighthouse sheet', 'FLoRA', 'Retraction Watch'
  url               TEXT,
  licence           TEXT,
  attribution       TEXT                        -- credit line to publish with the data
) STRICT;

CREATE TABLE source_dataset (                   -- one imported version of a source
  source_dataset_id INTEGER PRIMARY KEY,
  source_id         INTEGER NOT NULL REFERENCES source,
  version           TEXT,                       -- release tag, snapshot date or file hash
  retrieved_at      TEXT NOT NULL,              -- ISO 8601
  UNIQUE (source_id, version)
) STRICT;

CREATE TABLE source_record (
  source_record_id  INTEGER PRIMARY KEY,
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset ON DELETE CASCADE,
  record_key        TEXT NOT NULL,              -- the source's own stable id, e.g. FReD's effect_uid
  UNIQUE (source_dataset_id, record_key)
) STRICT;

-- Only cells the other tables do not hold: unmodelled, unparseable, or overruled by another source.
CREATE TABLE source_value (
  source_record_id  INTEGER NOT NULL REFERENCES source_record ON DELETE CASCADE,
  field             TEXT NOT NULL,
  value             TEXT NOT NULL,
  PRIMARY KEY (source_record_id, field)
) STRICT, WITHOUT ROWID;

-- ── Lighthouse taxonomy: field ← discipline ← subdiscipline; clusters ────────

CREATE TABLE research_field (
  research_field_id INTEGER PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE discipline (
  discipline_id     INTEGER PRIMARY KEY,
  research_field_id INTEGER NOT NULL REFERENCES research_field,
  name              TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE subdiscipline (
  subdiscipline_id  INTEGER PRIMARY KEY,
  discipline_id     INTEGER NOT NULL REFERENCES discipline,
  name              TEXT NOT NULL,
  UNIQUE (discipline_id, name)
) STRICT;

CREATE TABLE cluster (
  cluster_id        INTEGER PRIMARY KEY,
  discipline_id     INTEGER NOT NULL REFERENCES discipline,
  name              TEXT NOT NULL,
  UNIQUE (discipline_id, name)
) STRICT;

-- ── Effects (Lighthouse) ────────────────────────────────────────────────────

CREATE TABLE effect (
  effect_id         INTEGER PRIMARY KEY,
  slug              TEXT NOT NULL UNIQUE,       -- stable public id, e.g. 'elderly_priming'
  name              TEXT NOT NULL,
  description       TEXT,
  subdiscipline_id  INTEGER NOT NULL REFERENCES subdiscipline,  -- discipline and field follow from this
  curated_status    TEXT NOT NULL DEFAULT 'unknown'
                    CHECK (curated_status IN ('replicated','not_replicated','mixed','reversed','unknown')),
  source_dataset_id INTEGER REFERENCES source_dataset
) STRICT;

CREATE TABLE effect_cluster (
  effect_id         INTEGER NOT NULL REFERENCES effect ON DELETE CASCADE,
  cluster_id        INTEGER NOT NULL REFERENCES cluster ON DELETE CASCADE,
  position          INTEGER NOT NULL CHECK (position >= 1),   -- 1 = the effect's primary cluster
  PRIMARY KEY (effect_id, cluster_id),
  UNIQUE (effect_id, position)
) STRICT, WITHOUT ROWID;

-- ── Geography and organisations ─────────────────────────────────────────────

CREATE TABLE country (
  iso2              TEXT PRIMARY KEY CHECK (length(iso2) = 2 AND iso2 = upper(iso2)),
  name              TEXT NOT NULL UNIQUE,
  geo_name          TEXT                        -- name in the Natural Earth map geometry, when it differs
) STRICT;

-- One tree: institutions at the root, departments beneath them. An affiliation
-- points at the most specific unit known, so no row stores both a department
-- and its institution (that would be a transitive dependency).
CREATE TABLE organisation (
  organisation_id   INTEGER PRIMARY KEY,
  parent_id         INTEGER REFERENCES organisation,   -- NULL = institution, otherwise a department
  name              TEXT NOT NULL
) STRICT;

CREATE TABLE institution (                      -- attributes that only institutions have
  organisation_id   INTEGER PRIMARY KEY REFERENCES organisation ON DELETE CASCADE,
  ror               TEXT UNIQUE,
  openalex_id       TEXT UNIQUE,
  institution_type  TEXT CHECK (institution_type IN ('education','facility','government','healthcare','company','nonprofit','archive','other')),
  city              TEXT,
  country_iso2      TEXT REFERENCES country,
  latitude          REAL CHECK (latitude BETWEEN -90 AND 90),
  longitude         REAL CHECK (longitude BETWEEN -180 AND 180)
) STRICT;

CREATE TABLE department (                       -- canonical departments, derived from affiliation text
  organisation_id   INTEGER PRIMARY KEY REFERENCES organisation ON DELETE CASCADE,
  slug              TEXT NOT NULL               -- unique within its institution (enforced by trigger below)
) STRICT;

-- ── People ──────────────────────────────────────────────────────────────────

CREATE TABLE author (
  author_id         INTEGER PRIMARY KEY,
  display_name      TEXT NOT NULL,
  orcid             TEXT UNIQUE CHECK (orcid IS NULL OR orcid GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9X]'),
  openalex_id       TEXT UNIQUE
) STRICT;

CREATE TABLE author_name_variant (
  author_id         INTEGER NOT NULL REFERENCES author ON DELETE CASCADE,
  name              TEXT NOT NULL,
  PRIMARY KEY (author_id, name)
) STRICT, WITHOUT ROWID;

-- Career history (ORCID employment, curated corrections).
CREATE TABLE author_affiliation (
  author_id         INTEGER NOT NULL REFERENCES author ON DELETE CASCADE,
  organisation_id   INTEGER NOT NULL REFERENCES organisation,
  start_year        INTEGER NOT NULL,
  end_year          INTEGER,                    -- NULL = current
  role              TEXT,
  source_dataset_id INTEGER REFERENCES source_dataset,
  PRIMARY KEY (author_id, organisation_id, start_year),
  CHECK (end_year IS NULL OR end_year >= start_year)
) STRICT, WITHOUT ROWID;

-- ── Works ───────────────────────────────────────────────────────────────────

CREATE TABLE publisher (
  publisher_id      INTEGER PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE venue (
  venue_id          INTEGER PRIMARY KEY,
  name              TEXT NOT NULL,
  issn_l            TEXT UNIQUE,
  openalex_id       TEXT UNIQUE,
  publisher_id      INTEGER REFERENCES publisher
) STRICT;

CREATE TABLE work (
  work_id           INTEGER PRIMARY KEY,
  doi               TEXT UNIQUE CHECK (doi IS NULL OR (doi = lower(doi) AND doi GLOB '10.*/*')),  -- normalised, lower case
  openalex_id       TEXT UNIQUE,
  pmid              TEXT UNIQUE,
  title             TEXT NOT NULL,
  publication_year  INTEGER CHECK (publication_year BETWEEN 1600 AND 2100),
  work_type         TEXT,                       -- Crossref/OpenAlex type, e.g. 'journal-article'
  venue_id          INTEGER REFERENCES venue,
  volume            TEXT,
  issue             TEXT,
  pages             TEXT,
  language          TEXT,
  url               TEXT,                       -- landing page; the only identifier some replications have
  oa_url            TEXT,
  oa_status         TEXT CHECK (oa_status IN ('gold','green','hybrid','bronze','diamond','closed')),
  source_dataset_id INTEGER REFERENCES source_dataset   -- where the kept title and year come from
) STRICT;

-- Formatted references as a source supplies them. They contain author names, so erasing an author drops them.
CREATE TABLE work_reference (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  format            TEXT NOT NULL CHECK (format IN ('apa','bibtex')),
  text              TEXT NOT NULL,
  PRIMARY KEY (work_id, source_dataset_id, format)
) STRICT, WITHOUT ROWID;

-- Author names as a source prints them, until they are resolved into author/authorship (OpenAlex, ORCID).
CREATE TABLE byline_author (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  position          INTEGER NOT NULL CHECK (position >= 1),
  given_name        TEXT,
  family_name       TEXT,
  literal_name      TEXT,                       -- consortia and names the source did not split
  orcid             TEXT CHECK (orcid IS NULL OR orcid GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9X]'),
  PRIMARY KEY (work_id, source_dataset_id, position)   -- a row without any name is an erased author
) STRICT, WITHOUT ROWID;

CREATE TABLE authorship (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  author_id         INTEGER NOT NULL REFERENCES author ON DELETE CASCADE,
  author_order      INTEGER NOT NULL CHECK (author_order >= 1),   -- first/middle/last is derived (view)
  is_corresponding  INTEGER NOT NULL DEFAULT 0 CHECK (is_corresponding IN (0,1)),
  PRIMARY KEY (work_id, author_id),
  UNIQUE (work_id, author_order)
) STRICT, WITHOUT ROWID;

CREATE TABLE credit_role (                      -- CRediT contributor roles per authorship
  work_id           INTEGER NOT NULL,
  author_id         INTEGER NOT NULL,
  role              TEXT NOT NULL,
  PRIMARY KEY (work_id, author_id, role),
  FOREIGN KEY (work_id, author_id) REFERENCES authorship ON DELETE CASCADE
) STRICT, WITHOUT ROWID;

-- Affiliation text exactly as printed on papers; departments are derived from it.
CREATE TABLE raw_affiliation (
  raw_affiliation_id INTEGER PRIMARY KEY,
  text              TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE authorship_affiliation (
  work_id           INTEGER NOT NULL,
  author_id         INTEGER NOT NULL,
  raw_affiliation_id INTEGER NOT NULL REFERENCES raw_affiliation,
  PRIMARY KEY (work_id, author_id, raw_affiliation_id),
  FOREIGN KEY (work_id, author_id) REFERENCES authorship ON DELETE CASCADE
) STRICT, WITHOUT ROWID;

-- One derivation per distinct string (not per paper): the derivation panel in the beta.
CREATE TABLE raw_affiliation_match (
  raw_affiliation_id INTEGER PRIMARY KEY REFERENCES raw_affiliation ON DELETE CASCADE,
  organisation_id   INTEGER REFERENCES organisation,       -- NULL when it could not be placed
  method            TEXT NOT NULL CHECK (method IN ('unit','keyword','unassigned','curated')),
  matched_fragment  TEXT,
  parser_version    TEXT NOT NULL,
  CHECK ((method = 'unassigned') = (organisation_id IS NULL))
) STRICT;

-- Institutions a source reads in an affiliation string; a string can name several.
CREATE TABLE raw_affiliation_institution (
  raw_affiliation_id INTEGER NOT NULL REFERENCES raw_affiliation ON DELETE CASCADE,
  organisation_id   INTEGER NOT NULL REFERENCES institution ON DELETE CASCADE,
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  PRIMARY KEY (raw_affiliation_id, organisation_id, source_dataset_id)
) STRICT, WITHOUT ROWID;

-- OpenAlex topic hierarchy: domain ← field ← subfield ← topic.
CREATE TABLE topic_domain   (topic_domain_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE topic_field    (topic_field_id INTEGER PRIMARY KEY, topic_domain_id INTEGER NOT NULL REFERENCES topic_domain, name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE topic_subfield (topic_subfield_id INTEGER PRIMARY KEY, topic_field_id INTEGER NOT NULL REFERENCES topic_field, name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE topic (
  topic_id          INTEGER PRIMARY KEY,
  topic_subfield_id INTEGER NOT NULL REFERENCES topic_subfield,
  openalex_id       TEXT UNIQUE,
  name              TEXT NOT NULL
) STRICT;

CREATE TABLE work_topic (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  topic_id          INTEGER NOT NULL REFERENCES topic,
  score             REAL CHECK (score BETWEEN 0 AND 1),
  PRIMARY KEY (work_id, topic_id)
) STRICT, WITHOUT ROWID;

-- ── Citations and attention ─────────────────────────────────────────────────

-- Counts as supplied by a source (e.g. OpenAlex counts_by_year). Kept even when
-- individual citations are also stored, because sources rarely supply both completely.
CREATE TABLE work_citation_count (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  year              INTEGER NOT NULL,
  citations         INTEGER NOT NULL CHECK (citations >= 0),
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  PRIMARY KEY (work_id, year, source_dataset_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE work_citation_total (              -- not the sum of the yearly counts, which cover recent years only
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  citations         INTEGER NOT NULL CHECK (citations >= 0),
  PRIMARY KEY (work_id, source_dataset_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE citation (
  citing_work_id    INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  cited_work_id     INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  PRIMARY KEY (citing_work_id, cited_work_id),
  CHECK (citing_work_id <> cited_work_id)
) STRICT, WITHOUT ROWID;

-- Stance of one citation, from a licensed source (e.g. scite) or our classifier.
CREATE TABLE citation_stance (
  citing_work_id    INTEGER NOT NULL,
  cited_work_id     INTEGER NOT NULL,
  stance            TEXT NOT NULL CHECK (stance IN ('supporting','mentioning','contrasting')),
  method            TEXT NOT NULL,              -- e.g. 'scite', 'classifier-v1'
  PRIMARY KEY (citing_work_id, cited_work_id, method),
  FOREIGN KEY (citing_work_id, cited_work_id) REFERENCES citation ON DELETE CASCADE
) STRICT, WITHOUT ROWID;

CREATE TABLE attention_count (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  channel           TEXT NOT NULL CHECK (channel IN ('news','policy','wikipedia','social','syllabi','blogs')),
  count             INTEGER NOT NULL CHECK (count >= 0),
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,   -- its retrieved_at dates the count
  PRIMARY KEY (work_id, channel, source_dataset_id)
) STRICT, WITHOUT ROWID;

-- ── Evidence about effects and works ────────────────────────────────────────

-- How a work relates to an effect: the role and the curator's summary belong to the pair.
CREATE TABLE effect_work (
  effect_id         INTEGER NOT NULL REFERENCES effect ON DELETE CASCADE,
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  role              TEXT NOT NULL CHECK (role IN ('foundational','replication','reproduction','critique','meta_analysis','commentary','other')),
  summary           TEXT,
  position          INTEGER NOT NULL CHECK (position >= 1),   -- curator's display order within the effect
  source_dataset_id INTEGER REFERENCES source_dataset,
  PRIMARY KEY (effect_id, work_id, role),
  UNIQUE (effect_id, position)
) STRICT, WITHOUT ROWID;

CREATE TABLE effect_work_source (
  source_record_id  INTEGER PRIMARY KEY REFERENCES source_record ON DELETE CASCADE,
  effect_id         INTEGER NOT NULL,
  work_id           INTEGER NOT NULL,
  role              TEXT NOT NULL,
  FOREIGN KEY (effect_id, work_id, role) REFERENCES effect_work ON DELETE CASCADE
) STRICT;

CREATE TABLE wikipedia_article (
  wikipedia_article_id INTEGER PRIMARY KEY,
  url               TEXT NOT NULL UNIQUE CHECK (url LIKE 'https://%.wikipedia.org/%'),
  page_id           INTEGER,                    -- unique only within one language edition
  title             TEXT NOT NULL,
  created_year      INTEGER
) STRICT;

CREATE TABLE wikipedia_pageview (
  wikipedia_article_id INTEGER NOT NULL REFERENCES wikipedia_article ON DELETE CASCADE,
  year              INTEGER NOT NULL,
  views             INTEGER NOT NULL CHECK (views >= 0),
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  PRIMARY KEY (wikipedia_article_id, year, source_dataset_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE effect_wikipedia (
  effect_id         INTEGER NOT NULL REFERENCES effect ON DELETE CASCADE,
  wikipedia_article_id INTEGER NOT NULL REFERENCES wikipedia_article ON DELETE CASCADE,
  relevance         TEXT NOT NULL CHECK (relevance IN ('effect_article','more_general','non_related')),
  position          INTEGER NOT NULL CHECK (position >= 1),
  PRIMARY KEY (effect_id, wikipedia_article_id),
  UNIQUE (effect_id, position)
) STRICT, WITHOUT ROWID;

-- ── Replication evidence (FLoRA, FReD) ───────────────────────────────────────

-- Outcome vocabularies as data (FLoRA's outcome_vocabulary.json): one set of
-- categories per dimension, plus the raw spellings that map onto them.
CREATE TABLE outcome_dimension (
  dimension         TEXT PRIMARY KEY CHECK (dimension IN ('replication','computational','robustness'))
) STRICT, WITHOUT ROWID;

CREATE TABLE outcome_category (
  dimension         TEXT NOT NULL REFERENCES outcome_dimension,
  code              TEXT NOT NULL,              -- e.g. 'successful', 'qualified', 'technical_failure'
  label             TEXT NOT NULL,
  definition        TEXT,
  assessed          INTEGER NOT NULL CHECK (assessed IN (0,1)),   -- 0 for 'not checked' / 'missing'
  PRIMARY KEY (dimension, code)
) STRICT, WITHOUT ROWID;

CREATE TABLE outcome_alias (
  dimension         TEXT NOT NULL,
  alias             TEXT NOT NULL,              -- raw value as found in sources, lower-cased
  code              TEXT NOT NULL,
  PRIMARY KEY (dimension, alias),
  FOREIGN KEY (dimension, code) REFERENCES outcome_category
) STRICT, WITHOUT ROWID;

-- An original paper and a paper that attempts to replicate or reproduce it
-- (a FLoRA reference pair). Design facts of the replicating study (preregistered,
-- Registered Report) are on that work, via work_practice; verdicts are in replication_outcome.
CREATE TABLE replication_link (
  replication_link_id INTEGER PRIMARY KEY,
  original_work_id  INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  replicating_work_id INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  kind              TEXT NOT NULL CHECK (kind IN ('replication','reproduction')),
  closeness         TEXT CHECK (closeness IN ('direct','close','conceptual')),
  sites             INTEGER CHECK (sites >= 1),
  author_overlap    INTEGER CHECK (author_overlap >= 0),   -- authors shared by both papers, as coded by the source
  UNIQUE (original_work_id, replicating_work_id, kind),
  CHECK (original_work_id <> replicating_work_id)
) STRICT;

-- The records that report a pair: FLoRA and FReD often both do.
CREATE TABLE replication_link_source (
  source_record_id  INTEGER PRIMARY KEY REFERENCES source_record ON DELETE CASCADE,
  replication_link_id INTEGER NOT NULL REFERENCES replication_link ON DELETE CASCADE
) STRICT;

-- One record's verdict on its pair, per dimension; v_replication_outcome picks one per pair.
CREATE TABLE replication_outcome (
  source_record_id  INTEGER NOT NULL REFERENCES replication_link_source ON DELETE CASCADE,
  dimension         TEXT NOT NULL,
  code              TEXT NOT NULL,
  quote             TEXT,
  quote_source      TEXT,                       -- where the quote comes from, e.g. 'abstract'
  PRIMARY KEY (source_record_id, dimension),
  FOREIGN KEY (dimension, code) REFERENCES outcome_category
) STRICT, WITHOUT ROWID;

-- Curation history of a pair (candidate → validated), for FLoRA's validation workflow.
CREATE TABLE replication_link_review (
  replication_link_id INTEGER NOT NULL REFERENCES replication_link ON DELETE CASCADE,
  decided_at        TEXT NOT NULL,              -- ISO 8601
  status            TEXT NOT NULL CHECK (status IN ('candidate','validated','rejected','needs_review')),
  reviewer          TEXT NOT NULL,
  note              TEXT,
  PRIMARY KEY (replication_link_id, decided_at)
) STRICT, WITHOUT ROWID;

-- A finding within an original paper (FReD's unit; SCORE's "claim").
CREATE TABLE claim (
  claim_id          INTEGER PRIMARY KEY,
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  description       TEXT NOT NULL,
  claim_text        TEXT,                       -- the sentence in the paper, when quoted
  page              TEXT,
  discipline_label  TEXT,                       -- the source's wording, not mapped to the Lighthouse taxonomy
  effect_id         INTEGER REFERENCES effect ON DELETE SET NULL,  -- the Lighthouse effect it is an instance of, when known
  UNIQUE (work_id, description)
) STRICT;

CREATE TABLE keyword (
  keyword_id        INTEGER PRIMARY KEY,
  name              TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE claim_keyword (
  claim_id          INTEGER NOT NULL REFERENCES claim ON DELETE CASCADE,
  keyword_id        INTEGER NOT NULL REFERENCES keyword,
  PRIMARY KEY (claim_id, keyword_id)
) STRICT, WITHOUT ROWID;

-- One source record testing a finding. Its pair follows from replication_link_source.
CREATE TABLE claim_replication (
  source_record_id  INTEGER PRIMARY KEY REFERENCES replication_link_source ON DELETE CASCADE,
  claim_id          INTEGER NOT NULL REFERENCES claim ON DELETE CASCADE,
  code              TEXT,                       -- category in the 'replication' dimension
  quote             TEXT,
  quote_source      TEXT,
  dimension         TEXT GENERATED ALWAYS AS ('replication') VIRTUAL,   -- exists only for the foreign key
  FOREIGN KEY (dimension, code) REFERENCES outcome_category
) STRICT;

CREATE TABLE estimate_type (
  code              TEXT PRIMARY KEY,           -- as sources spell it, e.g. 'd', 'etasq (partial)', 'test statistic'
  is_standardised   INTEGER CHECK (is_standardised IN (0,1))
) STRICT, WITHOUT ROWID;

-- An estimate of a claim, reported in a paper: the original paper or a replication.
-- Whether it is the original estimate follows from reported_in_work_id = claim.work_id (view).
CREATE TABLE estimate (
  estimate_id       INTEGER PRIMARY KEY,
  claim_id          INTEGER NOT NULL REFERENCES claim ON DELETE CASCADE,
  reported_in_work_id INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  study_label       TEXT,
  n                 INTEGER CHECK (n > 0),
  type_code         TEXT REFERENCES estimate_type,
  value             REAL,                       -- numeric value, when the reported value is a number
  value_reported    TEXT,                       -- as reported, when it is not a plain number
  ci_low            REAL,
  ci_high           REAL,
  p_value           REAL CHECK (p_value BETWEEN 0 AND 1),
  p_comparator      TEXT CHECK (p_comparator IN ('<','<=','=','>=','>')),
  p_tails           INTEGER CHECK (p_tails IN (1,2)),
  nested            INTEGER CHECK (nested IN (0,1)),
  derivation        TEXT,                       -- where it was read or how it was computed, e.g. 'p. 11, Table 1'
  not_convertible_reason TEXT,                  -- why it cannot become a common effect size
  CHECK (ci_low IS NULL OR ci_high IS NULL OR ci_low <= ci_high),
  CHECK (value IS NULL OR value_reported IS NULL),
  CHECK (value IS NOT NULL OR value_reported IS NOT NULL OR n IS NOT NULL OR p_value IS NOT NULL)   -- N alone still feeds power
) STRICT;

-- Several records can rest on the same original estimate, which is stored once.
CREATE TABLE claim_replication_estimate (
  source_record_id  INTEGER NOT NULL REFERENCES claim_replication ON DELETE CASCADE,
  estimate_id       INTEGER NOT NULL REFERENCES estimate ON DELETE CASCADE,
  PRIMARY KEY (source_record_id, estimate_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE notice_publication (
  notice_publication_id INTEGER PRIMARY KEY,
  doi               TEXT UNIQUE,
  pmid              TEXT UNIQUE,
  CHECK (doi IS NOT NULL OR pmid IS NOT NULL)
) STRICT;

CREATE TABLE integrity_notice (
  integrity_notice_id INTEGER PRIMARY KEY,
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  kind              TEXT NOT NULL CHECK (kind IN ('retraction','expression_of_concern','correction','reinstatement')),
  notice_date       TEXT CHECK (notice_date IS NULL OR notice_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  notice_publication_id INTEGER REFERENCES notice_publication,   -- one notice can cover several works
  source_dataset_id INTEGER REFERENCES source_dataset,
  UNIQUE (work_id, kind, notice_date)
) STRICT;

CREATE TABLE integrity_notice_reason (
  integrity_notice_id INTEGER NOT NULL REFERENCES integrity_notice ON DELETE CASCADE,
  reason            TEXT NOT NULL,
  PRIMARY KEY (integrity_notice_id, reason)
) STRICT, WITHOUT ROWID;

CREATE TABLE work_practice (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  practice          TEXT NOT NULL CHECK (practice IN ('preregistration','registered_report','open_data','open_code','open_materials','coi_statement','reporting_guideline')),
  status            TEXT NOT NULL CHECK (status IN ('yes','partial','no','unknown')),
  method            TEXT NOT NULL CHECK (method IN ('curated','registry','detected')),
  source_dataset_id INTEGER NOT NULL REFERENCES source_dataset,
  PRIMARY KEY (work_id, practice, method, source_dataset_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE work_practice_evidence (           -- one paper can have a registration per study
  work_id           INTEGER NOT NULL,
  practice          TEXT NOT NULL,
  method            TEXT NOT NULL,
  source_dataset_id INTEGER NOT NULL,
  url               TEXT NOT NULL,
  PRIMARY KEY (work_id, practice, method, source_dataset_id, url),
  FOREIGN KEY (work_id, practice, method, source_dataset_id) REFERENCES work_practice ON DELETE CASCADE
) STRICT, WITHOUT ROWID;

-- statcheck-style recomputation of one reported test.
CREATE TABLE stat_check (
  stat_check_id     INTEGER PRIMARY KEY,
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  test_text         TEXT NOT NULL,              -- e.g. 't(58) = 2.41'
  reported_p        REAL NOT NULL CHECK (reported_p BETWEEN 0 AND 1),
  recomputed_p      REAL NOT NULL CHECK (recomputed_p BETWEEN 0 AND 1),
  decision_error    INTEGER NOT NULL CHECK (decision_error IN (0,1)),   -- depends on alpha and tails, so stored
  tool_version      TEXT NOT NULL
) STRICT;

CREATE TABLE replicability_prediction (
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  method            TEXT NOT NULL,              -- e.g. 'SCORE repliCATS', 'SCORE Replication Markets'
  probability       REAL NOT NULL CHECK (probability BETWEEN 0 AND 1),
  source_dataset_id INTEGER REFERENCES source_dataset,
  PRIMARY KEY (work_id, method)
) STRICT, WITHOUT ROWID;

-- ── Post-publication review (PubPeer) ───────────────────────────────────────

CREATE TABLE pubpeer_comment (
  pubpeer_comment_id INTEGER PRIMARY KEY,
  work_id           INTEGER NOT NULL REFERENCES work ON DELETE CASCADE,
  external_id       TEXT UNIQUE,
  posted_at         TEXT NOT NULL,
  commenter         TEXT NOT NULL,              -- pseudonym or signed name, as shown publicly
  is_author_response INTEGER NOT NULL CHECK (is_author_response IN (0,1)),
  excerpt           TEXT,
  url               TEXT
) STRICT;

CREATE TABLE pubpeer_comment_coding (           -- machine-coded, reviewable
  pubpeer_comment_id INTEGER PRIMARY KEY REFERENCES pubpeer_comment ON DELETE CASCADE,
  sentiment         TEXT NOT NULL CHECK (sentiment IN ('positive','neutral','critical')),
  coder             TEXT NOT NULL,              -- classifier version or reviewer
  reviewed          INTEGER NOT NULL DEFAULT 0 CHECK (reviewed IN (0,1))
) STRICT;

CREATE TABLE pubpeer_comment_topic (
  pubpeer_comment_id INTEGER NOT NULL REFERENCES pubpeer_comment ON DELETE CASCADE,
  topic             TEXT NOT NULL CHECK (topic IN ('statistics','image','data','methods','interpretation','praise','question')),
  PRIMARY KEY (pubpeer_comment_id, topic)
) STRICT, WITHOUT ROWID;

-- ── Integrity triggers (rules a CHECK cannot express) ───────────────────────

-- A department's parent must be an institution, and department slugs are unique per institution.
CREATE TRIGGER department_parent_is_institution BEFORE INSERT ON department
BEGIN
  SELECT RAISE(ABORT, 'department must sit directly under an institution')
  WHERE NOT EXISTS (
    SELECT 1 FROM organisation d JOIN organisation p ON p.organisation_id = d.parent_id
    WHERE d.organisation_id = NEW.organisation_id AND p.parent_id IS NULL);
  SELECT RAISE(ABORT, 'department slug already used in this institution')
  WHERE EXISTS (
    SELECT 1 FROM department x
    JOIN organisation xo ON xo.organisation_id = x.organisation_id
    JOIN organisation no ON no.organisation_id = NEW.organisation_id
    WHERE x.slug = NEW.slug AND xo.parent_id = no.parent_id);
END;

CREATE TRIGGER institution_is_root BEFORE INSERT ON institution
BEGIN
  SELECT RAISE(ABORT, 'an institution cannot sit under another organisation')
  WHERE (SELECT parent_id FROM organisation WHERE organisation_id = NEW.organisation_id) IS NOT NULL;
END;

-- An effect's clusters must belong to the effect's own discipline.
CREATE TRIGGER effect_cluster_same_discipline BEFORE INSERT ON effect_cluster
BEGIN
  SELECT RAISE(ABORT, 'cluster belongs to a different discipline than the effect')
  WHERE (SELECT s.discipline_id FROM effect e JOIN subdiscipline s USING (subdiscipline_id) WHERE e.effect_id = NEW.effect_id)
     IS NOT (SELECT discipline_id FROM cluster WHERE cluster_id = NEW.cluster_id);
END;

-- A finding can only be tested by a pair whose original is the finding's own paper.
CREATE TRIGGER claim_replication_same_original BEFORE INSERT ON claim_replication
BEGIN
  SELECT RAISE(ABORT, 'claim belongs to a different paper than the pair''s original')
  WHERE (SELECT work_id FROM claim WHERE claim_id = NEW.claim_id)
     IS NOT (SELECT l.original_work_id FROM replication_link_source s JOIN replication_link l USING (replication_link_id)
             WHERE s.source_record_id = NEW.source_record_id);
END;

-- An estimate is reported either in the claim's own paper or in a paper that replicates it.
CREATE TRIGGER estimate_reported_in_related_work BEFORE INSERT ON estimate
BEGIN
  SELECT RAISE(ABORT, 'estimate is reported in a paper that is neither the claim''s paper nor a replication of it')
  WHERE NEW.reported_in_work_id IS NOT (SELECT work_id FROM claim WHERE claim_id = NEW.claim_id)
    AND NOT EXISTS (
      SELECT 1 FROM claim c JOIN replication_link l ON l.original_work_id = c.work_id
      WHERE c.claim_id = NEW.claim_id AND l.replicating_work_id = NEW.reported_in_work_id);
END;

CREATE TRIGGER claim_replication_estimate_fits BEFORE INSERT ON claim_replication_estimate
BEGIN
  SELECT RAISE(ABORT, 'estimate belongs to another claim or another pair')
  WHERE NOT EXISTS (
    SELECT 1 FROM claim_replication cr
    JOIN replication_link_source s USING (source_record_id)
    JOIN replication_link l USING (replication_link_id)
    JOIN estimate e ON e.claim_id = cr.claim_id AND e.reported_in_work_id IN (l.original_work_id, l.replicating_work_id)
    WHERE cr.source_record_id = NEW.source_record_id AND e.estimate_id = NEW.estimate_id);
END;

-- ── Indexes for the pages' main lookups ─────────────────────────────────────

CREATE INDEX ix_discipline_field      ON discipline (research_field_id);
CREATE INDEX ix_subdiscipline_disc    ON subdiscipline (discipline_id);
CREATE INDEX ix_cluster_discipline    ON cluster (discipline_id);
CREATE INDEX ix_effect_subdiscipline  ON effect (subdiscipline_id);
CREATE INDEX ix_effect_cluster_cluster ON effect_cluster (cluster_id);
CREATE INDEX ix_effect_work_work      ON effect_work (work_id);
CREATE INDEX ix_effect_wiki_article   ON effect_wikipedia (wikipedia_article_id);
CREATE INDEX ix_org_parent            ON organisation (parent_id);
CREATE INDEX ix_institution_country   ON institution (country_iso2);
CREATE INDEX ix_authorship_author     ON authorship (author_id);
CREATE INDEX ix_author_aff_org        ON author_affiliation (organisation_id);
CREATE INDEX ix_auth_aff_raw          ON authorship_affiliation (raw_affiliation_id);
CREATE INDEX ix_raw_institution_org   ON raw_affiliation_institution (organisation_id);
CREATE INDEX ix_raw_match_org         ON raw_affiliation_match (organisation_id);
CREATE INDEX ix_work_venue            ON work (venue_id);
CREATE INDEX ix_work_year             ON work (publication_year);
CREATE INDEX ix_work_topic_topic      ON work_topic (topic_id);
CREATE INDEX ix_citation_cited        ON citation (cited_work_id);
CREATE INDEX ix_repl_original         ON replication_link (original_work_id);
CREATE INDEX ix_repl_replicating      ON replication_link (replicating_work_id);
CREATE INDEX ix_repl_outcome_code     ON replication_outcome (dimension, code);
CREATE INDEX ix_claim_work            ON claim (work_id);
CREATE INDEX ix_claim_effect          ON claim (effect_id);
CREATE INDEX ix_claim_repl_claim      ON claim_replication (claim_id);
CREATE INDEX ix_claim_repl_code       ON claim_replication (dimension, code);
CREATE INDEX ix_claim_repl_estimate   ON claim_replication_estimate (estimate_id);
CREATE INDEX ix_claim_keyword         ON claim_keyword (keyword_id);
CREATE INDEX ix_link_source_link      ON replication_link_source (replication_link_id);
CREATE INDEX ix_effect_work_source    ON effect_work_source (effect_id, work_id, role);
CREATE INDEX ix_byline_family         ON byline_author (family_name);
CREATE INDEX ix_notice_publication    ON integrity_notice (notice_publication_id);
CREATE INDEX ix_estimate_claim        ON estimate (claim_id);
CREATE INDEX ix_estimate_work         ON estimate (reported_in_work_id);
CREATE INDEX ix_notice_work           ON integrity_notice (work_id);
CREATE INDEX ix_stat_check_work       ON stat_check (work_id);
CREATE INDEX ix_pubpeer_work          ON pubpeer_comment (work_id);

-- ════════════════════════════════════════════════════════════════════════════
-- Views: derived values, computed on read. Nothing below stores data.
-- ════════════════════════════════════════════════════════════════════════════

-- Full taxonomy path of each effect.
CREATE VIEW v_effect AS
SELECT e.effect_id, e.slug, e.name, e.description, e.curated_status,
       s.subdiscipline_id, s.name AS subdiscipline,
       d.discipline_id,    d.name AS discipline,
       f.research_field_id, f.name AS research_field
FROM effect e
JOIN subdiscipline s  USING (subdiscipline_id)
JOIN discipline d     USING (discipline_id)
JOIN research_field f USING (research_field_id);

-- Author position as first / middle / last, derived from author_order.
CREATE VIEW v_authorship AS
SELECT a.work_id, a.author_id, a.author_order, a.is_corresponding,
       CASE WHEN a.author_order = 1 THEN 'first'
            WHEN a.author_order = (SELECT max(author_order) FROM authorship b WHERE b.work_id = a.work_id) THEN 'last'
            ELSE 'middle' END AS author_position
FROM authorship a;

-- Most serious integrity notice per work (retraction > concern > correction).
CREATE VIEW v_work_integrity AS
SELECT work_id,
       max(kind = 'retraction') AND NOT max(kind = 'reinstatement') AS is_retracted,
       max(kind = 'expression_of_concern') AS has_concern,
       sum(kind = 'correction')            AS corrections
FROM integrity_notice GROUP BY work_id;

-- The verdict shown for a pair: the first record imported wins when several give one.
CREATE VIEW v_replication_outcome AS
SELECT s.replication_link_id, o.dimension, o.code, o.quote, o.quote_source, min(o.source_record_id) AS source_record_id
FROM replication_outcome o JOIN replication_link_source s USING (source_record_id)
GROUP BY s.replication_link_id, o.dimension;

-- Replication record of each original work, from the pairs' replication-dimension verdicts.
CREATE VIEW v_work_replication AS
SELECT l.original_work_id AS work_id,
       sum(l.kind = 'replication')                      AS replications,
       sum(l.kind = 'reproduction')                     AS reproductions,
       sum(o.code = 'successful')                       AS succeeded,
       sum(o.code = 'mixed')                            AS mixed,
       sum(o.code = 'failed')                           AS failed,
       sum(o.code IS NOT NULL AND c.assessed = 1
           AND o.code NOT IN ('successful','mixed','failed')) AS other_assessed
FROM replication_link l
LEFT JOIN v_replication_outcome o ON o.replication_link_id = l.replication_link_id AND o.dimension = 'replication'
LEFT JOIN outcome_category c ON c.dimension = o.dimension AND c.code = o.code
GROUP BY l.original_work_id;

-- Share of the replicating paper's authors who also wrote the original, in percent.
CREATE VIEW v_author_overlap AS
SELECT l.replication_link_id, l.author_overlap,
       round(100.0 * l.author_overlap / (SELECT max(position) FROM byline_author b WHERE b.work_id = l.replicating_work_id), 1) AS author_overlap_pct
FROM replication_link l WHERE l.author_overlap IS NOT NULL;

-- Estimates labelled original or replication (derived: original when reported in the claim's own paper).
CREATE VIEW v_estimate AS
SELECT e.*, c.work_id AS claim_work_id,
       CASE WHEN e.reported_in_work_id = c.work_id THEN 'original' ELSE 'replication' END AS estimate_role
FROM estimate e JOIN claim c USING (claim_id);

-- Organisation with its institution (itself, or its parent for a department) and country.
CREATE VIEW v_organisation AS
SELECT o.organisation_id, CASE WHEN o.parent_id IS NULL THEN 'institution' ELSE 'department' END AS kind, o.name,
       coalesce(p.organisation_id, o.organisation_id) AS institution_id,
       coalesce(p.name, o.name)                       AS institution_name,
       i.country_iso2
FROM organisation o
LEFT JOIN organisation p ON p.organisation_id = o.parent_id
JOIN institution i ON i.organisation_id = coalesce(p.organisation_id, o.organisation_id);

-- ── Views in the shape the current Flask site reads (data/data.json today) ──

CREATE VIEW v_classic_effect AS
SELECT e.effect_id AS sort_key, e.slug AS id, e.name, e.discipline, e.subdiscipline AS sub_discipline, e.research_field AS field,
       e.description, e.curated_status AS status,
       (SELECT json_group_array(name) FROM (
          SELECT c.name FROM effect_cluster ec JOIN cluster c USING (cluster_id)
          WHERE ec.effect_id = e.effect_id ORDER BY ec.position)) AS clusters_json   -- primary cluster first
FROM v_effect e;

CREATE VIEW v_classic_paper AS
SELECT ef.effect_id AS sort_effect, ew.position AS sort_position,
       ef.slug AS effect_id, ef.name AS effect_name,
       w.title, w.doi, w.publication_year AS year, a.text AS apa,
       ew.role AS classification, ew.summary,
       coalesce(i.is_retracted, 0) AS retracted,
       p.doi AS retraction_doi, CAST(substr(r.notice_date, 9) AS INTEGER) || ' ' || trim(substr('January  February March    April    May      June     July     August   SeptemberOctober  November December ',
         CAST(substr(r.notice_date, 6, 2) AS INTEGER) * 9 - 8, 9)) || ' ' || substr(r.notice_date, 1, 4) AS retraction_date, p.pmid AS retraction_pubmed_id
FROM effect_work ew
JOIN effect ef USING (effect_id)
JOIN work w USING (work_id)
LEFT JOIN work_reference a ON a.work_id = ew.work_id AND a.source_dataset_id = ew.source_dataset_id AND a.format = 'apa'
LEFT JOIN v_work_integrity i ON i.work_id = w.work_id
LEFT JOIN integrity_notice r ON i.is_retracted AND r.integrity_notice_id = (
  SELECT min(integrity_notice_id) FROM integrity_notice n WHERE n.work_id = w.work_id AND n.kind = 'retraction')
LEFT JOIN notice_publication p USING (notice_publication_id);

CREATE VIEW v_classic_wiki AS
SELECT ef.effect_id AS sort_effect, ew.position AS sort_position,
       ef.slug AS effect_id, ef.name, a.title, a.created_year AS year,
       CASE ew.relevance WHEN 'effect_article' THEN 'effect article'      -- the site's original wording,
                         WHEN 'more_general'   THEN 'more general article' -- which app.py filters on
                         ELSE 'non-related' END AS validation, a.url
FROM effect_wikipedia ew
JOIN effect ef USING (effect_id)
JOIN wikipedia_article a USING (wikipedia_article_id);
