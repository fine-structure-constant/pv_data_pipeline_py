from __future__ import annotations

import argparse
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from . import db
from .fetch import download_fulltext, extract_text_from_local
from .llm import call_deepseek, read_text_file
from .pubchem import lookup_entry


def cmd_init_db(_: argparse.Namespace) -> None:
    db.init_db()
    print("Initialized pipeline tables.")


def cmd_seed(args: argparse.Namespace) -> None:
    db.init_db()
    changed = db.seed_jobs(limit=args.limit)
    print(f"Seeded or refreshed {changed} DOI jobs from fa_cs_paper_compositions.")


def cmd_status(_: argparse.Namespace) -> None:
    db.init_db()
    rows = db.get_status()
    if not rows:
        print("No jobs. Run: python -m pvsk_pipeline seed")
        return
    for row in rows:
        print(f"{row['status']}: {row['count']}")
    print(f"extracted_rows: {db.count_extracted()}")


def process_one(job: dict, args: argparse.Namespace) -> None:
    doi = job["doi"]
    seed_composition = job.get("seed_composition")
    db.increment_attempts(doi)
    print(f"Processing {doi} ({seed_composition})")

    try:
        local_path = job.get("local_path")
        text_path = job.get("text_path")
        if args.force_redownload:
            local_path = None
            text_path = None

        if not local_path and not text_path:
            downloaded = download_fulltext(
                doi=doi,
                unpaywall_email=args.unpaywall_email,
                prefer_local=args.prefer_local,
                allow_metadata_fallback=not args.no_metadata_fallback,
            )
            if not downloaded:
                db.update_job(doi, status="no_fulltext", error="No accessible open full text found")
                print(f"  no_fulltext")
                return
            local_path = downloaded["local_path"]
            db.update_job(doi, status="downloaded", error=None, **downloaded)

        if not text_path:
            extracted = extract_text_from_local(local_path, doi)
            text_path = extracted["text_path"]
            db.update_job(doi, status="text_ready", error=None, **extracted)

        if args.no_llm:
            print("  text_ready (LLM skipped)")
            return

        article_text = read_text_file(text_path)
        if len(article_text.strip()) < 80:
            db.update_job(doi, status="failed", error="Extracted text too short")
            print("  failed: extracted text too short")
            return

        result = call_deepseek(article_text, doi=doi, seed_composition=seed_composition)
        inserted = db.upsert_extracted_records(doi, seed_composition, result["records"])
        db.update_job(doi, status="extracted", error=None)
        print(f"  extracted_records={inserted}")

    except Exception as exc:
        detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        db.update_job(doi, status="failed", error=detail)
        print(f"  failed: {detail}")


def process_jobs(jobs: list[dict], args: argparse.Namespace) -> None:
    workers = getattr(args, "workers", 1)
    if workers < 1:
        raise ValueError("--workers must be >= 1")

    if workers == 1 or len(jobs) <= 1:
        for job in jobs:
            process_one(job, args)
        return

    print(f"Processing {len(jobs)} job(s) with {workers} worker(s)")
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_doi = {executor.submit(process_one, job, args): job["doi"] for job in jobs}
        for future in as_completed(future_to_doi):
            doi = future_to_doi[future]
            try:
                future.result()
            except Exception as exc:
                detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
                db.update_job(doi, status="failed", error=detail)
                print(f"Processing {doi} failed outside job handler: {detail}")


def cmd_run(args: argparse.Namespace) -> None:
    db.init_db()
    statuses = ("pending", "downloaded", "text_ready", "failed") if args.retry_failed else (
        "pending",
        "downloaded",
        "text_ready",
    )
    jobs = db.get_next_jobs(args.limit, statuses=statuses)
    if not jobs:
        print("No runnable jobs found.")
        return
    process_jobs(jobs, args)


def cmd_run_range(args: argparse.Namespace) -> None:
    db.init_db()
    db.seed_jobs()

    if args.start < 0:
        raise ValueError("--start must be >= 0")
    if args.end < args.start:
        raise ValueError("--end must be >= --start")
    if args.batch_size < 1:
        raise ValueError("--batch-size must be >= 1")

    found_any = False
    for batch_start in range(args.start, args.end + 1, args.batch_size):
        batch_end = min(batch_start + args.batch_size - 1, args.end)
        jobs = db.get_jobs_by_index(batch_start, batch_end)
        if not jobs:
            continue

        found_any = True
        print(f"Batch {batch_start}-{batch_end}: {len(jobs)} job(s)")
        process_jobs(jobs, args)

    if not found_any:
        print(f"No jobs found for index range {args.start}-{args.end}.")
        return


def cmd_merge_non_mapbi3(args: argparse.Namespace) -> None:
    db.init_db()
    changed = db.merge_extracted_to_non_mapbi3(source_label=args.source_label)
    print(f"Merged or updated {changed} rows into perovskite_non_mapbi3_entries.")


def enrich_smiles_one(entry: dict, args: argparse.Namespace) -> bool:
    hit = lookup_entry(
        entry,
        timeout=args.pubchem_timeout,
        delay_seconds=args.pubchem_delay,
    )
    if not hit:
        print(
            f"No PubChem hit for id={entry['id']} "
            f"doi={entry['doi']} additive={entry.get('additive_abbreviation')}"
        )
        return False

    enrichment = {
        "source": "PubChem PUG REST",
        "enriched_at": datetime.now(timezone.utc).isoformat(),
        "query": hit.query,
        "query_type": hit.query_type,
        "pubchem_id": hit.pubchem_id,
        "smiles": hit.smiles,
        "molecular_formula": hit.molecular_formula,
        "molecular_weight": hit.molecular_weight,
        "iupac_name": hit.iupac_name,
    }
    if args.dry_run:
        print(
            f"DRY RUN id={entry['id']} doi={entry['doi']} "
            f"query={hit.query_type}:{hit.query} cid={hit.pubchem_id} smiles={hit.smiles}"
        )
        return True

    updated = db.update_entry_pubchem_enrichment(entry["id"], enrichment)
    if updated:
        print(
            f"Enriched id={entry['id']} doi={entry['doi']} "
            f"query={hit.query_type}:{hit.query} cid={hit.pubchem_id}"
        )
    return updated


def cmd_enrich_smiles(args: argparse.Namespace) -> None:
    db.init_db()
    if args.workers < 1:
        raise ValueError("--workers must be >= 1")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be >= 1")

    entries = db.get_entries_missing_smiles(limit=args.limit)
    if not entries:
        print("No entries missing SMILES with usable identifiers found.")
        return

    print(f"Found {len(entries)} entries missing SMILES.")
    if args.dry_run:
        print("Dry run: database will not be updated.")

    changed = 0
    if args.workers == 1 or len(entries) <= 1:
        for entry in entries:
            if enrich_smiles_one(entry, args):
                changed += 1
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            future_to_id = {executor.submit(enrich_smiles_one, entry, args): entry["id"] for entry in entries}
            for future in as_completed(future_to_id):
                try:
                    ok = future.result()
                except Exception as exc:
                    detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
                    print(f"SMILES enrichment failed for id={future_to_id[future]}: {detail}")
                    continue
                if ok:
                    changed += 1

    action = "matched" if args.dry_run else "updated"
    print(f"SMILES enrichment {action}: {changed}/{len(entries)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PVSK DOI full-text and DeepSeek extraction pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    init_db = sub.add_parser("init-db", help="create pipeline tables")
    init_db.set_defaults(func=cmd_init_db)

    seed = sub.add_parser("seed", help="seed DOI jobs from fa_cs_paper_compositions")
    seed.add_argument("--limit", type=int)
    seed.set_defaults(func=cmd_seed)

    status = sub.add_parser("status", help="show job and extraction counts")
    status.set_defaults(func=cmd_status)

    run = sub.add_parser("run", help="download full text, extract text, call DeepSeek, and write DB rows")
    run.add_argument("--limit", type=int, default=5)
    run.add_argument("--workers", type=int, default=1, help="number of articles to process concurrently")
    run.add_argument("--unpaywall-email", help="email required by Unpaywall API for OA lookup")
    run.add_argument("--prefer-local", action="store_true", help="try data/pdfs before web lookup")
    run.add_argument("--retry-failed", action="store_true", help="include failed jobs in the run queue")
    run.add_argument("--no-llm", action="store_true", help="stop after preparing text")
    run.add_argument("--no-metadata-fallback", action="store_true", help="do not use Crossref title/abstract when full text is unavailable")
    run.add_argument("--force-redownload", action="store_true", help="ignore existing local/text files and find full text again")
    run.set_defaults(func=cmd_run)

    run_range = sub.add_parser("run-range", help="process articles by fa_cs_paper_compositions DOI index")
    run_range.add_argument("--start", type=int, required=True)
    run_range.add_argument("--end", type=int, required=True)
    run_range.add_argument("--batch-size", type=int, default=10, help="number of indexed articles to process per batch")
    run_range.add_argument("--workers", type=int, default=1, help="number of articles to process concurrently within each batch")
    run_range.add_argument("--unpaywall-email", help="email required by Unpaywall API for OA lookup")
    run_range.add_argument("--prefer-local", action="store_true", help="try data/pdfs before web lookup")
    run_range.add_argument("--retry-failed", action="store_true", help="accepted for compatibility")
    run_range.add_argument("--no-llm", action="store_true", help="stop after preparing text")
    run_range.add_argument("--no-metadata-fallback", action="store_true", help="do not use Crossref title/abstract when full text is unavailable")
    run_range.add_argument("--force-redownload", action="store_true", help="ignore existing local/text files and find full text again")
    run_range.set_defaults(func=cmd_run_range)

    merge = sub.add_parser("merge-non-mapbi3", help="merge DeepSeek extracted records into perovskite_non_mapbi3_entries")
    merge.add_argument("--source-label", default="deepseek_pipeline")
    merge.set_defaults(func=cmd_merge_non_mapbi3)

    enrich = sub.add_parser("enrich-smiles", help="fill missing SMILES and molecular fields from PubChem")
    enrich.add_argument("--limit", type=int, help="maximum number of missing-SMILES rows to scan")
    enrich.add_argument("--workers", type=int, default=2, help="number of PubChem lookups to run concurrently")
    enrich.add_argument("--dry-run", action="store_true", help="show PubChem matches without updating the database")
    enrich.add_argument("--pubchem-timeout", type=int, default=20, help="PubChem request timeout in seconds")
    enrich.add_argument("--pubchem-delay", type=float, default=0.2, help="delay between lookup attempts inside one row")
    enrich.set_defaults(func=cmd_enrich_smiles)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
