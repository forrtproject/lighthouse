# Database structure

Reference for `data/lighthouse.db`. [`schema.sql`](schema.sql) is the definition; a test keeps this page in step with it. Design decisions, the build, ingestion and erasure are in [`README.md`](README.md).

## Overview

```mermaid
erDiagram
    source ||--o{ source_dataset : "has versions"
    source_dataset ||--o{ source_record : contains
    source_record ||--o{ source_value : "leftover cells"
    research_field ||--o{ discipline : ""
    discipline ||--o{ subdiscipline : ""
    subdiscipline ||--o{ effect : ""
    effect ||--o{ effect_work : ""
    work ||--o{ effect_work : "role, summary"
    work ||--o{ replication_link : "original or replicating"
    replication_link ||--o{ replication_link_source : "reported by"
    source_record ||--o| replication_link_source : ""
    replication_link_source ||--o{ replication_outcome : "pair verdict"
    replication_link_source ||--o| claim_replication : "finding verdict"
    work ||--o{ claim : findings
    claim ||--o{ claim_replication : ""
    claim ||--o{ estimate : ""
    claim_replication ||--o{ claim_replication_estimate : ""
    estimate ||--o{ claim_replication_estimate : ""
    venue ||--o{ work : ""
    work ||--o{ byline_author : "names as printed"
    work ||--o{ authorship : ""
    author ||--o{ authorship : ""
    work ||--o{ integrity_notice : ""
```

## Tables

**Bold** columns form the primary key. An arrow names the table a column refers to. Which tables are filled, and from where, is listed in [What fills each table](README.md#what-fills-each-table).

### Where data came from

Every imported row stays traceable to its source.

| Table | Holds | Columns |
|---|---|---|
| `source` | A data provider, with its licence and credit line | **source_id**, name, url, licence, attribution |
| `source_dataset` | One imported version of a source | **source_dataset_id**, source_id → source, version, retrieved_at |
| `source_record` | One row of that version, under the source's own id | **source_record_id**, source_dataset_id → source_dataset, record_key |
| `source_value` | Source cells no other table holds: unmodelled, unparseable or overruled | **source_record_id** → source_record, **field**, value |

### Effects and their taxonomy

Field → discipline → sub-discipline → effect. An effect stores only its sub-discipline; the rest follows.

| Table | Holds | Columns |
|---|---|---|
| `research_field` | Top level, e.g. Psychology | **research_field_id**, name |
| `discipline` | Discipline within a field | **discipline_id**, research_field_id → research_field, name |
| `subdiscipline` | Sub-discipline within a discipline | **subdiscipline_id**, discipline_id → discipline, name |
| `cluster` | Tag within a discipline | **cluster_id**, discipline_id → discipline, name |
| `effect` | A named research effect | **effect_id**, slug, name, description, subdiscipline_id → subdiscipline, curated_status, source_dataset_id → source_dataset |
| `effect_cluster` | Tags of an effect; position 1 is the primary one | **effect_id** → effect, **cluster_id** → cluster, position |

### Papers

`work` is the centre of the database: one row per paper, whichever sources mention it.

| Table | Holds | Columns |
|---|---|---|
| `work` | A paper, preprint, report or registration | **work_id**, doi, openalex_id, pmid, title, publication_year, work_type, venue_id → venue, volume, issue, pages, language, url, oa_url, oa_status, source_dataset_id → source_dataset |
| `venue` | Journal or repository | **venue_id**, name, issn_l, openalex_id, publisher_id → publisher |
| `publisher` | Publisher of a venue | **publisher_id**, name |
| `work_reference` | Formatted APA or BibTeX reference, per source | **work_id** → work, **source_dataset_id** → source_dataset, **format**, text |
| `byline_author` | Author names as a source prints them. A row without any name is an erased author | **work_id** → work, **source_dataset_id** → source_dataset, **position**, given_name, family_name, literal_name, orcid |

### Effects and papers

| Table | Holds | Columns |
|---|---|---|
| `effect_work` | What a paper is to an effect (foundational, replication, critique…), with the curator's summary | **effect_id** → effect, **work_id** → work, **role**, summary, position, source_dataset_id → source_dataset |
| `effect_work_source` | The sheet row behind each link | **source_record_id** → source_record, effect_id → effect_work, work_id → effect_work, role → effect_work |

### Replications

| Table | Holds | Columns |
|---|---|---|
| `replication_link` | An original paper and a paper that replicates or reproduces it | **replication_link_id**, original_work_id → work, replicating_work_id → work, kind, closeness, sites, author_overlap |
| `replication_link_source` | The records that report the pair | **source_record_id** → source_record, replication_link_id → replication_link |
| `replication_outcome` | One record's verdict on the pair, per dimension | **source_record_id** → replication_link_source, **dimension** → outcome_category, code → outcome_category, quote, quote_source |
| `replication_link_review` | Curation history of a pair | **replication_link_id** → replication_link, **decided_at**, status, reviewer, note |

### Outcome vocabulary

FLoRA's vocabulary, stored as data.

| Table | Holds | Columns |
|---|---|---|
| `outcome_dimension` | Replication, computational or robustness | **dimension** |
| `outcome_category` | Allowed verdicts per dimension | **dimension** → outcome_dimension, **code**, label, definition, assessed |
| `outcome_alias` | Spellings found in sources, and the verdict each maps to | **dimension** → outcome_category, **alias**, code → outcome_category |

### Findings and effect sizes

| Table | Holds | Columns |
|---|---|---|
| `claim` | A finding within an original paper | **claim_id**, work_id → work, description, claim_text, page, discipline_label, effect_id → effect |
| `keyword` | A tag for findings | **keyword_id**, name |
| `claim_keyword` | Tags of a finding | **claim_id** → claim, **keyword_id** → keyword |
| `claim_replication` | One record testing a finding, with its verdict | **source_record_id** → replication_link_source, claim_id → claim, code → outcome_category, quote, quote_source, dimension → outcome_category |
| `estimate` | A reported sample size, effect size or p-value | **estimate_id**, claim_id → claim, reported_in_work_id → work, study_label, n, type_code → estimate_type, value, value_reported, ci_low, ci_high, p_value, p_comparator, p_tails, nested, derivation, not_convertible_reason |
| `claim_replication_estimate` | The estimates a record compares | **source_record_id** → claim_replication, **estimate_id** → estimate |
| `estimate_type` | Effect size types, e.g. d or r | **code**, is_standardised |

### Retractions and corrections

| Table | Holds | Columns |
|---|---|---|
| `integrity_notice` | A retraction, correction, concern or reinstatement of a paper | **integrity_notice_id**, work_id → work, kind, notice_date, notice_publication_id → notice_publication, source_dataset_id → source_dataset |
| `notice_publication` | The published notice, which can cover several papers | **notice_publication_id**, doi, pmid |
| `integrity_notice_reason` | Stated reasons | **integrity_notice_id** → integrity_notice, **reason** |

### Open practices

| Table | Holds | Columns |
|---|---|---|
| `work_practice` | Whether a paper was preregistered, shares data and so on | **work_id** → work, **practice**, status, **method**, **source_dataset_id** → source_dataset |
| `work_practice_evidence` | Links that show it; a paper can have several registrations | **work_id** → work_practice, **practice** → work_practice, **method** → work_practice, **source_dataset_id** → work_practice, **url** |

### Wikipedia

| Table | Holds | Columns |
|---|---|---|
| `wikipedia_article` | An article | **wikipedia_article_id**, url, page_id, title, created_year |
| `effect_wikipedia` | How relevant an article is to an effect | **effect_id** → effect, **wikipedia_article_id** → wikipedia_article, relevance, position |
| `wikipedia_pageview` | Yearly views | **wikipedia_article_id** → wikipedia_article, **year**, views, **source_dataset_id** → source_dataset |

### People

Resolved identities, unlike the printed names in `byline_author`. Personal data: see [Erasing an entry](README.md#erasing-an-entry).

| Table | Holds | Columns |
|---|---|---|
| `author` | A person | **author_id**, display_name, orcid, openalex_id |
| `author_name_variant` | Other spellings of the name | **author_id** → author, **name** |
| `authorship` | A person's place in a paper's author list | **work_id** → work, **author_id** → author, author_order, is_corresponding |
| `credit_role` | CRediT contributor roles | **work_id** → authorship, **author_id** → authorship, **role** |
| `author_affiliation` | Career history | **author_id** → author, **organisation_id** → organisation, **start_year**, end_year, role, source_dataset_id → source_dataset |

### Institutions and affiliations

| Table | Holds | Columns |
|---|---|---|
| `country` | Country | **iso2**, name, geo_name |
| `organisation` | An institution, or a department when it has a parent | **organisation_id**, parent_id → organisation, name |
| `institution` | Details only institutions have | **organisation_id** → organisation, ror, openalex_id, institution_type, city, country_iso2 → country, latitude, longitude |
| `department` | Details only departments have | **organisation_id** → organisation, slug |
| `raw_affiliation` | Affiliation text as printed | **raw_affiliation_id**, text |
| `authorship_affiliation` | The affiliation text an author gave on a paper | **work_id** → authorship, **author_id** → authorship, **raw_affiliation_id** → raw_affiliation |
| `raw_affiliation_institution` | Institutions a source reads in that text | **raw_affiliation_id** → raw_affiliation, **organisation_id** → institution, **source_dataset_id** → source_dataset |
| `raw_affiliation_match` | Department our own parser reads in that text | **raw_affiliation_id** → raw_affiliation, organisation_id → organisation, method, matched_fragment, parser_version |

### Paper topics

OpenAlex's hierarchy: domain → field → subfield → topic.

| Table | Holds | Columns |
|---|---|---|
| `topic_domain` | Broadest level | **topic_domain_id**, name |
| `topic_field` | Field | **topic_field_id**, topic_domain_id → topic_domain, name |
| `topic_subfield` | Subfield | **topic_subfield_id**, topic_field_id → topic_field, name |
| `topic` | Topic | **topic_id**, topic_subfield_id → topic_subfield, openalex_id, name |
| `work_topic` | Topics of a paper, with the source's score | **work_id** → work, **topic_id** → topic, score |

### Citations and attention

Context, never a measure of quality.

| Table | Holds | Columns |
|---|---|---|
| `work_citation_count` | Citations per year | **work_id** → work, **year**, citations, **source_dataset_id** → source_dataset |
| `work_citation_total` | All citations; the yearly counts cover recent years only | **work_id** → work, **source_dataset_id** → source_dataset, citations |
| `citation` | One covered paper citing another | **citing_work_id** → work, **cited_work_id** → work |
| `citation_stance` | Whether a citation supports or contrasts | **citing_work_id** → citation, **cited_work_id** → citation, stance, **method** |
| `attention_count` | News, policy and social mentions | **work_id** → work, **channel**, count, **source_dataset_id** → source_dataset |

### Checks and comments

| Table | Holds | Columns |
|---|---|---|
| `stat_check` | A recomputed statistical test | **stat_check_id**, work_id → work, test_text, reported_p, recomputed_p, decision_error, tool_version |
| `replicability_prediction` | Predicted chance of replicating | **work_id** → work, **method**, probability, source_dataset_id → source_dataset |
| `pubpeer_comment` | A public comment | **pubpeer_comment_id**, work_id → work, external_id, posted_at, commenter, is_author_response, excerpt, url |
| `pubpeer_comment_coding` | Its coded sentiment | **pubpeer_comment_id** → pubpeer_comment, sentiment, coder, reviewed |
| `pubpeer_comment_topic` | What it is about | **pubpeer_comment_id** → pubpeer_comment, **topic** |

## Views

Views compute values when read, so nothing derived is stored.

| View | Shows |
|---|---|
| `v_effect` | Effects with their full taxonomy path |
| `v_authorship` | First, middle or last author |
| `v_work_integrity` | Whether a paper is retracted, has a concern or was corrected |
| `v_replication_outcome` | One verdict per pair and dimension; the first imported record wins |
| `v_work_replication` | Successes, failures and mixed results per original paper |
| `v_author_overlap` | Share of authors common to both papers |
| `v_estimate` | Estimates marked original or replication |
| `v_organisation` | Organisations with their institution and country |
| `v_classic_effect` | Effects, as the site reads them |
| `v_classic_paper` | Effect–paper rows, as the site reads them |
| `v_classic_wiki` | Wikipedia rows, as the site reads them |

## Rules the database enforces

Besides keys and allowed values, triggers reject:

- an institution placed under another organisation
- a department that is not directly under an institution, or repeats a slug within it
- an effect tagged with a cluster from another discipline
- a finding tested by a pair whose original is a different paper
- an estimate reported in a paper that is neither the finding's own nor a replication of it
- a record linked to an estimate from another finding or pair

Deleting a paper, author or source record also deletes the rows that depend on it. Use `erase.py` rather than SQL, so that shared rows are cleaned up and the entry is not imported again.

## Example queries

Replication record of one paper:

```sql
SELECT w.title, r.* FROM v_work_replication r JOIN work w USING (work_id)
WHERE w.doi = '10.1037/0022-3514.71.2.230';
```

Who reported a pair:

```sql
SELECT s.name, r.record_key
FROM replication_link_source l
JOIN source_record r USING (source_record_id)
JOIN source_dataset d USING (source_dataset_id)
JOIN source s USING (source_id)
WHERE l.replication_link_id = 1;
```

Original and replication effect sizes of a finding:

```sql
SELECT estimate_role, n, type_code, coalesce(value, value_reported) AS value
FROM v_estimate WHERE claim_id = 1;
```
