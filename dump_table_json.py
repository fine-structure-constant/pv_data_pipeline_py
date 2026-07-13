from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from psycopg2 import sql
from psycopg2.extras import RealDictCursor

from pvsk_pipeline.config import PROJECT_DIR
from pvsk_pipeline.db import connect


ALLOWED_TABLES = {
    "perovskite_non_mapbi3_entries",
    "pvsk_llm_extracted_entries",
}


def json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def default_output_path(table: str, jsonl: bool) -> Path:
    suffix = ".jsonl" if jsonl else ".json"
    return PROJECT_DIR / "data" / "exports" / f"{table}{suffix}"


def fetch_rows(table: str, limit: int | None) -> list[dict[str, Any]]:
    limit_sql = sql.SQL(" LIMIT %s") if limit else sql.SQL("")
    params: list[Any] = [limit] if limit else []
    query = sql.SQL("SELECT * FROM {} ORDER BY id").format(sql.Identifier(table)) + limit_sql
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(query, params)
        return list(cur.fetchall())


def write_json(rows: list[dict[str, Any]], output: Path, jsonl: bool, pretty: bool) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if jsonl:
        with output.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, default=json_default))
                f.write("\n")
        return

    indent = 2 if pretty else None
    output.write_text(
        json.dumps(rows, ensure_ascii=False, default=json_default, indent=indent),
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dump PVSK PostgreSQL table rows to JSON.")
    parser.add_argument(
        "--table",
        choices=sorted(ALLOWED_TABLES),
        default="perovskite_non_mapbi3_entries",
        help="table to dump",
    )
    parser.add_argument("--output", type=Path, help="output path; defaults to data/exports/<table>.json")
    parser.add_argument("--limit", type=int, help="maximum number of rows to dump")
    parser.add_argument("--jsonl", action="store_true", help="write newline-delimited JSON instead of one JSON array")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON array output")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be >= 1")

    output = args.output or default_output_path(args.table, args.jsonl)
    rows = fetch_rows(args.table, args.limit)
    write_json(rows, output=output, jsonl=args.jsonl, pretty=args.pretty)
    print(f"Dumped {len(rows)} rows from {args.table} to {output}")


if __name__ == "__main__":
    main()
