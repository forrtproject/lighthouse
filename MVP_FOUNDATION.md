# Lighthouse multilevel MVP foundation

This branch adds an independently testable DOI → author → institution slice alongside the existing effect map.

## Build the sample database

```powershell
.\.venv\Scripts\python.exe build_lighthouse_mvp.py --limit 25 --refresh
```

The command downloads the public FLoRA release, the pinned FReD 2026.11.2
Zenodo release, and the Metascience Observatory's current CC BY 4.0 replication
snapshot. It preserves permanent relationship and `effect_uid` identifiers,
keeps Observatory rows version-scoped, enriches a bounded DOI sample with
OpenAlex, and writes `data/lighthouse_mvp.sqlite`.

FReD's 2,175 effects and the Observatory's 8,883 snapshot rows are imported by
default. For a complete FLoRA import, use `--limit 0`. The default OpenAlex
enrichment is capped at 100 DOIs; set
`--openalex-limit 0` only with a project API key or snapshot strategy. Anonymous
API calls share a small network-level daily budget. Use `--skip-openalex` for a
fully local rebuild from cached FLoRA/FReD files.

## Run

```powershell
.\.venv\Scripts\python.exe app.py
```

Open:

- `http://127.0.0.1:8080/dossiers`
- `http://127.0.0.1:8080/dossier/paper/<DOI>`
- `http://127.0.0.1:8080/dossier/author/<OpenAlex-author-id>`
- `http://127.0.0.1:8080/dossier/institution/<OpenAlex-institution-id>`

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Scope and limitations

- This is a vertical slice, not the production database migration.
- FLoRA relationships, FReD effect records, Observatory snapshot rows, and OpenAlex entities are included.
- Source-specific denominators are displayed separately because the Observatory contains FReD-derived and other overlapping records.
- FReD source-reported outcomes remain criterion/source fields; the importer does not manufacture a harmonized success label.
- SQLite is used for local demonstration. Production should use the FLoRA PostgreSQL identity/versioning pattern.
- Author/institution summaries cover only records imported into this database. They are not complete career or university evaluations.
- Citation counts and future Altmetric data are contextual attention measures, not rigor measures.
- Work-time affiliations are preserved; current affiliations must not be projected backward.
- The importer stores raw OpenAlex payloads as source assertions so that resolution decisions remain auditable.
