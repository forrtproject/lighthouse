# Lighthouse multilevel MVP foundation

This branch adds an independently testable DOI → author → institution slice alongside the existing effect map.

## Build the sample database

```powershell
.\.venv\Scripts\python.exe build_lighthouse_mvp.py --limit 25 --refresh
```

The command downloads the public FLoRA release, preserves permanent relationship IDs, enriches DOI works with OpenAlex, and writes `data/lighthouse_mvp.sqlite`.

For a complete FLoRA import, use `--limit 0`. Configure `OPENALEX_API_KEY` first or replace API calls with the OpenAlex snapshot strategy; anonymous API calls share a very small network-level daily budget.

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
- FLoRA relationships and OpenAlex entities are included; FReD `effect_uid` ingestion is the next adapter.
- SQLite is used for local demonstration. Production should use the FLoRA PostgreSQL identity/versioning pattern.
- Author/institution summaries cover only records imported into this database. They are not complete career or university evaluations.
- Citation counts and future Altmetric data are contextual attention measures, not rigor measures.
- Work-time affiliations are preserved; current affiliations must not be projected backward.
- The importer stores raw OpenAlex payloads as source assertions so that resolution decisions remain auditable.
