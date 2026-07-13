CREATE TABLE IF NOT EXISTS pvsk_article_jobs (
    doi text PRIMARY KEY,
    seed_composition text,
    status text NOT NULL DEFAULT 'pending',
    fulltext_url text,
    content_type text,
    local_path text,
    text_path text,
    error text,
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS pvsk_article_jobs_status_idx
    ON pvsk_article_jobs (status);

CREATE TABLE IF NOT EXISTS pvsk_llm_extracted_entries (
    id bigserial PRIMARY KEY,
    doi text NOT NULL REFERENCES pvsk_article_jobs(doi) ON DELETE CASCADE,
    source_record_index integer NOT NULL,
    seed_composition text,
    solar_cell_structure text,
    perovskite_composition text NOT NULL,
    additive_abbreviation text,
    additive_role text,
    cas_number text,
    pubchem_id text,
    smiles text,
    molecular_formula text,
    molecular_weight text,
    pce_before numeric,
    pce_after numeric,
    pce_delta_abs numeric,
    pce_delta_relative_pct numeric,
    stability_metric text,
    stability_before text,
    stability_after text,
    device_area_cm2 numeric,
    evidence text,
    source_section text,
    confidence numeric,
    raw_record jsonb NOT NULL,
    extracted_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (doi, source_record_index)
);

CREATE INDEX IF NOT EXISTS pvsk_llm_extracted_entries_doi_idx
    ON pvsk_llm_extracted_entries (doi);

CREATE INDEX IF NOT EXISTS pvsk_llm_extracted_entries_composition_idx
    ON pvsk_llm_extracted_entries (perovskite_composition);

