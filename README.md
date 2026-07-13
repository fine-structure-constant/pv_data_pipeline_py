# PVSK DeepSeek Extraction Pipeline

This project turns DOI seeds from `fa_cs_paper_compositions` into structured
perovskite records with DeepSeek.

The pipeline is intentionally stateful:

1. Seed jobs from the existing PostgreSQL table.
2. Resolve open full text from DOI/Crossref/optional Unpaywall.
3. Extract text from HTML or PDF.
4. Ask DeepSeek to emit strict JSON matching `prompts/extraction_schema.json`.
5. Upsert extracted rows into PostgreSQL.

Paywalled articles are not bypassed. They are marked as `no_fulltext` so they
can be retried later after PDFs are supplied.

## Setup

```powershell
cd D:\desktop\data_crawl_pdf_llm_code\pvsk_deepseek_pipeline
python -m pip install -r requirements.txt
```

The script reads the DeepSeek key from:

```text
..\deepseek apikey.txt
```

Database defaults:

```text
PGHOST=localhost
PGPORT=5432
PGDATABASE=pvsk_app
PGUSER=pvsk_app
PGPASSWORD=pvsk123
```

## Usage

Create tables and seed 2000 DOI jobs:

```powershell
python -m pvsk_pipeline init-db
python -m pvsk_pipeline seed
```

Show status:

```powershell
python -m pvsk_pipeline status
```

Process a small batch:

```powershell
python -m pvsk_pipeline run --limit 5 --unpaywall-email you@example.com
```

Process an indexed range in batches:

```powershell
python -m pvsk_pipeline run-range --start 0 --end 99 --batch-size 10 --workers 2 --unpaywall-email you@example.com
```

If ScienceDirect access depends on your browser login, pass your active
ScienceDirect cookie only in the current terminal session:

```powershell
$env:SCIENCEDIRECT_COOKIE="your browser Cookie header"
python -m pvsk_pipeline run-range --start 0 --end 99 --batch-size 5 --workers 2 --retry-failed --force-redownload
```

Process local PDFs first:

```powershell
python -m pvsk_pipeline run --limit 20 --workers 2 --prefer-local
```

Preview PubChem SMILES enrichment without writing to the database:

```powershell
python -m pvsk_pipeline enrich-smiles --limit 50 --dry-run --workers 2
```

Fill missing SMILES and molecular fields from PubChem:

```powershell
python -m pvsk_pipeline enrich-smiles --workers 2
```

Merge LLM extracted rows into `perovskite_non_mapbi3_entries`:

```powershell
python merge_extracted_to_non_mapbi3.py
```

Dump merged rows to JSON:

```powershell
python dump_table_json.py --table perovskite_non_mapbi3_entries --pretty
```

Dump the raw LLM extraction table instead:

```powershell
python dump_table_json.py --table pvsk_llm_extracted_entries --output data/exports/llm_extracted.json --pretty
```

Put PDFs in `data/pdfs`. Use filenames produced by this project when possible,
or place PDFs there and set `local_path` in `pvsk_article_jobs` manually.

## Output Tables

- `pvsk_article_jobs`: DOI-level status and full-text source tracking.
- `pvsk_llm_extracted_entries`: DeepSeek structured records aligned with the
  existing perovskite schema.

Statuses:

- `pending`
- `downloaded`
- `text_ready`
- `extracted`
- `no_fulltext`
- `failed`
