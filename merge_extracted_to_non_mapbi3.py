from __future__ import annotations

import argparse

from pvsk_pipeline import db


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Merge pvsk_llm_extracted_entries into perovskite_non_mapbi3_entries."
    )
    parser.add_argument(
        "--source-label",
        default="deepseek_pipeline",
        help="source_file label used for merged LLM rows",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    db.init_db()
    changed = db.merge_extracted_to_non_mapbi3(source_label=args.source_label)
    print(f"Merged or updated {changed} rows into perovskite_non_mapbi3_entries.")


if __name__ == "__main__":
    main()
