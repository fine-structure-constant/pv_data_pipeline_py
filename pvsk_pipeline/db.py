from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extras import Json, RealDictCursor, execute_values

from .config import DbConfig, PROJECT_DIR


def connect():
    cfg = DbConfig()
    return psycopg2.connect(
        host=cfg.host,
        port=cfg.port,
        dbname=cfg.database,
        user=cfg.user,
        password=cfg.password,
    )


def init_db() -> None:
    schema = (PROJECT_DIR / "sql" / "schema.sql").read_text(encoding="utf-8")
    with connect() as conn, conn.cursor() as cur:
        cur.execute(schema)


def seed_jobs(limit: int | None = None) -> int:
    limit_sql = "LIMIT %s" if limit else ""
    params: tuple[Any, ...] = (limit,) if limit else ()
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            INSERT INTO pvsk_article_jobs (doi, seed_composition)
            SELECT doi, composition
            FROM fa_cs_paper_compositions
            ORDER BY doi
            {limit_sql}
            ON CONFLICT (doi) DO UPDATE SET
                seed_composition = EXCLUDED.seed_composition,
                updated_at = now()
            """,
            params,
        )
        return cur.rowcount


def get_status() -> list[dict[str, Any]]:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT status, count(*) AS count
            FROM pvsk_article_jobs
            GROUP BY status
            ORDER BY status
            """
        )
        return list(cur.fetchall())


def get_next_jobs(limit: int, statuses: tuple[str, ...]) -> list[dict[str, Any]]:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            SELECT doi, seed_composition, status, fulltext_url, local_path, text_path
            FROM pvsk_article_jobs
            WHERE status = ANY(%s)
            ORDER BY updated_at, doi
            LIMIT %s
            """,
            (list(statuses), limit),
        )
        return list(cur.fetchall())


def get_jobs_by_index(start: int, end: int) -> list[dict[str, Any]]:
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            """
            WITH indexed AS (
                SELECT
                    row_number() OVER (ORDER BY source.doi) - 1 AS article_index,
                    source.doi,
                    source.composition AS source_composition
                FROM fa_cs_paper_compositions AS source
            )
            SELECT
                indexed.article_index,
                indexed.doi,
                COALESCE(job.seed_composition, indexed.source_composition) AS seed_composition,
                COALESCE(job.status, 'pending') AS status,
                job.fulltext_url,
                job.local_path,
                job.text_path
            FROM indexed
            LEFT JOIN pvsk_article_jobs AS job ON job.doi = indexed.doi
            WHERE indexed.article_index BETWEEN %s AND %s
            ORDER BY indexed.article_index
            """,
            (start, end),
        )
        return list(cur.fetchall())


def update_job(doi: str, **fields: Any) -> None:
    if not fields:
        return
    assignments = [f"{key} = %s" for key in fields]
    values = list(fields.values())
    values.append(doi)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE pvsk_article_jobs
            SET {", ".join(assignments)}, updated_at = now()
            WHERE doi = %s
            """,
            values,
        )


def increment_attempts(doi: str) -> None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE pvsk_article_jobs
            SET attempts = attempts + 1, updated_at = now()
            WHERE doi = %s
            """,
            (doi,),
        )


def upsert_extracted_records(
    doi: str,
    seed_composition: str | None,
    records: list[dict[str, Any]],
) -> int:
    rows = []
    for idx, record in enumerate(records, start=1):
        rows.append(
            (
                doi,
                idx,
                seed_composition,
                record.get("solar_cell_structure"),
                record.get("perovskite_composition"),
                record.get("additive_abbreviation"),
                record.get("additive_role"),
                record.get("cas_number"),
                record.get("pubchem_id"),
                record.get("smiles"),
                record.get("molecular_formula"),
                record.get("molecular_weight"),
                record.get("pce_before"),
                record.get("pce_after"),
                record.get("pce_delta_abs"),
                record.get("pce_delta_relative_pct"),
                record.get("stability_metric"),
                record.get("stability_before"),
                record.get("stability_after"),
                record.get("device_area_cm2"),
                record.get("evidence"),
                record.get("source_section"),
                record.get("confidence"),
                json.dumps(record, ensure_ascii=False),
            )
        )

    with connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM pvsk_llm_extracted_entries WHERE doi = %s", (doi,))
        if not rows:
            return 0
        execute_values(
            cur,
            """
            INSERT INTO pvsk_llm_extracted_entries (
                doi, source_record_index, seed_composition, solar_cell_structure,
                perovskite_composition, additive_abbreviation, additive_role,
                cas_number, pubchem_id, smiles, molecular_formula, molecular_weight,
                pce_before, pce_after, pce_delta_abs, pce_delta_relative_pct,
                stability_metric, stability_before, stability_after, device_area_cm2,
                evidence, source_section, confidence, raw_record
            )
            VALUES %s
            ON CONFLICT (doi, source_record_index) DO UPDATE SET
                seed_composition = EXCLUDED.seed_composition,
                solar_cell_structure = EXCLUDED.solar_cell_structure,
                perovskite_composition = EXCLUDED.perovskite_composition,
                additive_abbreviation = EXCLUDED.additive_abbreviation,
                additive_role = EXCLUDED.additive_role,
                cas_number = EXCLUDED.cas_number,
                pubchem_id = EXCLUDED.pubchem_id,
                smiles = EXCLUDED.smiles,
                molecular_formula = EXCLUDED.molecular_formula,
                molecular_weight = EXCLUDED.molecular_weight,
                pce_before = EXCLUDED.pce_before,
                pce_after = EXCLUDED.pce_after,
                pce_delta_abs = EXCLUDED.pce_delta_abs,
                pce_delta_relative_pct = EXCLUDED.pce_delta_relative_pct,
                stability_metric = EXCLUDED.stability_metric,
                stability_before = EXCLUDED.stability_before,
                stability_after = EXCLUDED.stability_after,
                device_area_cm2 = EXCLUDED.device_area_cm2,
                evidence = EXCLUDED.evidence,
                source_section = EXCLUDED.source_section,
                confidence = EXCLUDED.confidence,
                raw_record = EXCLUDED.raw_record,
                extracted_at = now()
            """,
            rows,
            page_size=100,
        )
        return len(rows)


def count_extracted() -> int:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pvsk_llm_extracted_entries")
        return int(cur.fetchone()[0])


def get_entries_missing_smiles(limit: int | None = None) -> list[dict[str, Any]]:
    limit_sql = "LIMIT %s" if limit else ""
    params: tuple[Any, ...] = (limit,) if limit else ()
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(
            f"""
            SELECT
                id,
                doi,
                source_record_index,
                additive_abbreviation,
                additive_role,
                cas_number,
                pubchem_id,
                molecular_formula,
                molecular_weight,
                raw_record
            FROM pvsk_llm_extracted_entries
            WHERE (smiles IS NULL OR btrim(smiles) = '')
              AND (
                    NULLIF(btrim(COALESCE(pubchem_id, '')), '') IS NOT NULL
                 OR NULLIF(btrim(COALESCE(cas_number, '')), '') IS NOT NULL
                 OR NULLIF(btrim(COALESCE(additive_abbreviation, '')), '') IS NOT NULL
              )
            ORDER BY id
            {limit_sql}
            """,
            params,
        )
        return list(cur.fetchall())


def update_entry_pubchem_enrichment(entry_id: int, enrichment: dict[str, Any]) -> bool:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE pvsk_llm_extracted_entries
            SET
                pubchem_id = COALESCE(NULLIF(btrim(pubchem_id), ''), %s),
                smiles = COALESCE(NULLIF(btrim(smiles), ''), %s),
                molecular_formula = COALESCE(NULLIF(btrim(molecular_formula), ''), %s),
                molecular_weight = COALESCE(NULLIF(btrim(molecular_weight), ''), %s),
                raw_record = raw_record || jsonb_build_object('_pubchem_enrichment', %s::jsonb)
            WHERE id = %s
            """,
            (
                enrichment.get("pubchem_id"),
                enrichment.get("smiles"),
                enrichment.get("molecular_formula"),
                enrichment.get("molecular_weight"),
                Json(enrichment),
                entry_id,
            ),
        )
        return cur.rowcount > 0


def ensure_non_mapbi3_table(cur) -> None:
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS perovskite_non_mapbi3_entries (
            id bigserial PRIMARY KEY,
            source_file text NOT NULL,
            source_sheet text NOT NULL,
            source_row integer NOT NULL,
            solar_cell_structure text,
            perovskite_composition text NOT NULL,
            additive_abbreviation text,
            cas_number text,
            pubchem_id text,
            smiles text,
            molecular_formula text,
            molecular_weight text,
            pce_before numeric,
            pce_after numeric,
            pce_delta_abs numeric,
            pce_delta_relative_pct numeric,
            doi text,
            inserted_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT perovskite_non_mapbi3_entries_source_unique
                UNIQUE (source_file, source_sheet, source_row)
        )
        """
    )
    cur.execute(
        """
        CREATE INDEX IF NOT EXISTS perovskite_non_mapbi3_entries_composition_idx
            ON perovskite_non_mapbi3_entries (perovskite_composition)
        """
    )
    cur.execute(
        """
        CREATE INDEX IF NOT EXISTS perovskite_non_mapbi3_entries_doi_idx
            ON perovskite_non_mapbi3_entries (doi)
        """
    )


def merge_extracted_to_non_mapbi3(source_label: str = "deepseek_pipeline") -> int:
    with connect() as conn, conn.cursor() as cur:
        ensure_non_mapbi3_table(cur)
        cur.execute(
            """
            DELETE FROM perovskite_non_mapbi3_entries
            WHERE source_file = %s
              AND source_sheet = 'pvsk_llm_extracted_entries'
            """,
            (source_label,),
        )
        cur.execute(
            """
            INSERT INTO perovskite_non_mapbi3_entries (
                source_file,
                source_sheet,
                source_row,
                solar_cell_structure,
                perovskite_composition,
                additive_abbreviation,
                cas_number,
                pubchem_id,
                smiles,
                molecular_formula,
                molecular_weight,
                pce_before,
                pce_after,
                pce_delta_abs,
                pce_delta_relative_pct,
                doi
            )
            SELECT
                %s AS source_file,
                'pvsk_llm_extracted_entries' AS source_sheet,
                id AS source_row,
                solar_cell_structure,
                perovskite_composition,
                additive_abbreviation,
                cas_number,
                pubchem_id,
                smiles,
                molecular_formula,
                molecular_weight,
                pce_before,
                pce_after,
                pce_delta_abs,
                pce_delta_relative_pct,
                doi
            FROM pvsk_llm_extracted_entries
            WHERE doi <> 'test/deepseek-connectivity'
              AND perovskite_composition IS NOT NULL
              AND lower(replace(perovskite_composition, '_', '')) <> 'mapbi3'
            ON CONFLICT (source_file, source_sheet, source_row) DO UPDATE SET
                solar_cell_structure = EXCLUDED.solar_cell_structure,
                perovskite_composition = EXCLUDED.perovskite_composition,
                additive_abbreviation = EXCLUDED.additive_abbreviation,
                cas_number = EXCLUDED.cas_number,
                pubchem_id = EXCLUDED.pubchem_id,
                smiles = EXCLUDED.smiles,
                molecular_formula = EXCLUDED.molecular_formula,
                molecular_weight = EXCLUDED.molecular_weight,
                pce_before = EXCLUDED.pce_before,
                pce_after = EXCLUDED.pce_after,
                pce_delta_abs = EXCLUDED.pce_delta_abs,
                pce_delta_relative_pct = EXCLUDED.pce_delta_relative_pct,
                doi = EXCLUDED.doi,
                updated_at = now()
            """,
            (source_label,),
        )
        return cur.rowcount


def relative_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_DIR.resolve()))
    except ValueError:
        return str(path.resolve())
