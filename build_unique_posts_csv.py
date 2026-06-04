#!/usr/bin/env python3
"""Create a note_id-level analysis copy from the merged Rednote CSV."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT_CSV = ROOT / "analysis_outputs" / "rednote_merged_analysis_ready.csv"
OUTPUT_CSV = ROOT / "analysis_outputs" / "rednote_unique_posts_analysis_ready.csv"
REPORT_JSON = ROOT / "analysis_outputs" / "deduplication_report.json"

ADDED_FIELDS = [
    "appeared_in_files",
    "appeared_in_categories",
    "source_file_count",
    "source_category_count",
    "duplicate_source_row_count",
    "dedup_text_variants",
    "dedup_title_variants",
    "dedup_desc_variants",
    "dedup_tag_variants",
    "dedup_engagement_variants",
    "dedup_selected_reason",
]


def int_value(row: dict[str, str], field: str) -> int:
    try:
        return int(float((row.get(field) or "0").strip()))
    except ValueError:
        return 0


def unique_nonempty(values: list[str]) -> list[str]:
    return sorted({value.strip() for value in values if value and value.strip()})


def variant_count(rows: list[dict[str, str]], field: str) -> int:
    return len({(row.get(field) or "").strip() for row in rows})


def choose_representative(rows: list[dict[str, str]]) -> tuple[dict[str, str], str]:
    """Pick the most informative row while keeping all source context elsewhere."""

    def score(row: dict[str, str]) -> tuple[int, int, int, int]:
        text_len = int_value(row, "analysis_text_length")
        engagement = int_value(row, "engagement_count")
        field_completeness = sum(1 for value in row.values() if value and value.strip())
        global_row = -int_value(row, "global_row_id")
        return (text_len, engagement, field_completeness, global_row)

    selected = max(rows, key=score)
    reasons = []
    if variant_count(rows, "analysis_text") > 1:
        reasons.append("selected_longest_analysis_text")
    if variant_count(rows, "engagement_count") > 1:
        reasons.append("then_highest_engagement")
    if not reasons:
        reasons.append("duplicate_rows_identical_for_key_text_fields")
    return selected.copy(), "|".join(reasons)


def summarize_differences(rows: list[dict[str, str]]) -> dict[str, int | bool]:
    return {
        "row_count": len(rows),
        "text_variants": variant_count(rows, "analysis_text"),
        "title_variants": variant_count(rows, "title"),
        "desc_variants": variant_count(rows, "desc"),
        "tag_variants": variant_count(rows, "tag_list"),
        "liked_count_variants": variant_count(rows, "liked_count_numeric"),
        "share_count_variants": variant_count(rows, "share_count_numeric"),
        "engagement_variants": variant_count(rows, "engagement_count"),
        "text_identical": variant_count(rows, "analysis_text") == 1,
    }


def main() -> None:
    if not INPUT_CSV.exists():
        raise FileNotFoundError(f"Missing input CSV: {INPUT_CSV}")

    with INPUT_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    missing_note_id_rows: list[dict[str, str]] = []
    for row in rows:
        note_id = (row.get("note_id") or "").strip()
        if note_id:
            grouped[note_id].append(row)
        else:
            missing_note_id_rows.append(row)

    unique_rows: list[dict[str, str]] = []
    duplicate_group_summaries: list[dict[str, object]] = []
    text_variant_counter: Counter = Counter()

    for note_id, note_rows in sorted(grouped.items()):
        selected, reason = choose_representative(note_rows)
        files = unique_nonempty([row.get("source_file", "") for row in note_rows])
        categories = unique_nonempty([row.get("source_category", "") for row in note_rows])
        summary = summarize_differences(note_rows)

        selected.update(
            {
                "appeared_in_files": "|".join(files),
                "appeared_in_categories": "|".join(categories),
                "source_file_count": str(len(files)),
                "source_category_count": str(len(categories)),
                "duplicate_source_row_count": str(len(note_rows)),
                "dedup_text_variants": str(summary["text_variants"]),
                "dedup_title_variants": str(summary["title_variants"]),
                "dedup_desc_variants": str(summary["desc_variants"]),
                "dedup_tag_variants": str(summary["tag_variants"]),
                "dedup_engagement_variants": str(summary["engagement_variants"]),
                "dedup_selected_reason": reason,
            }
        )
        unique_rows.append(selected)

        if len(note_rows) > 1:
            text_variant_counter[str(summary["text_variants"])] += 1
            duplicate_group_summaries.append(
                {
                    "note_id": note_id,
                    "selected_global_row_id": selected.get("global_row_id", ""),
                    "appeared_in_files": files,
                    "appeared_in_categories": categories,
                    **summary,
                }
            )

    for row in missing_note_id_rows:
        selected = row.copy()
        selected.update(
            {
                "appeared_in_files": row.get("source_file", ""),
                "appeared_in_categories": row.get("source_category", ""),
                "source_file_count": "1" if row.get("source_file") else "0",
                "source_category_count": "1" if row.get("source_category") else "0",
                "duplicate_source_row_count": "1",
                "dedup_text_variants": "1",
                "dedup_title_variants": "1",
                "dedup_desc_variants": "1",
                "dedup_tag_variants": "1",
                "dedup_engagement_variants": "1",
                "dedup_selected_reason": "missing_note_id_kept_as_unique_row",
            }
        )
        unique_rows.append(selected)

    output_fields = fieldnames + [field for field in ADDED_FIELDS if field not in fieldnames]
    with OUTPUT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(unique_rows)

    duplicate_groups = [item for item in duplicate_group_summaries if item["row_count"] > 1]
    text_different_groups = [item for item in duplicate_groups if item["text_variants"] > 1]
    engagement_different_groups = [item for item in duplicate_groups if item["engagement_variants"] > 1]

    report = {
        "input_csv": str(INPUT_CSV),
        "output_csv": str(OUTPUT_CSV),
        "input_rows": len(rows),
        "unique_output_rows": len(unique_rows),
        "rows_removed_from_unique_view": len(rows) - len(unique_rows),
        "unique_note_ids": len(grouped),
        "missing_note_id_rows_kept": len(missing_note_id_rows),
        "duplicate_note_id_groups": len(duplicate_groups),
        "duplicate_groups_with_different_analysis_text": len(text_different_groups),
        "duplicate_groups_with_different_engagement": len(engagement_different_groups),
        "duplicate_group_text_variant_distribution": dict(text_variant_counter),
        "selection_rule": [
            "Group rows by note_id.",
            "Keep the row with the longest analysis_text.",
            "If tied, keep the row with the highest engagement_count.",
            "If tied, keep the most complete row and then the earliest global_row_id.",
            "Aggregate appeared_in_files and appeared_in_categories into new fields.",
        ],
        "sample_duplicate_groups_with_different_text": text_different_groups[:20],
        "sample_duplicate_groups_with_different_engagement": engagement_different_groups[:20],
        "notes": [
            "The merged CSV and original source CSV files were not modified.",
            "Duplicate rows were removed only in this unique-post analysis copy.",
            "Text/title/description/tag/engagement variant counts are retained per selected row.",
        ],
    }

    with REPORT_JSON.open("w", encoding="utf-8", newline="") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)

    print(f"Wrote {OUTPUT_CSV}")
    print(f"Wrote {REPORT_JSON}")
    print(f"Input rows: {len(rows)}")
    print(f"Unique rows: {len(unique_rows)}")
    print(f"Rows removed from unique view: {len(rows) - len(unique_rows)}")
    print(f"Duplicate groups with different analysis_text: {len(text_different_groups)}")


if __name__ == "__main__":
    main()
