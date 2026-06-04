#!/usr/bin/env python3
"""Build an analysis-ready merged CSV without modifying source files."""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT_DIR = ROOT / "Cleaned_data"
OUTPUT_DIR = ROOT / "analysis_outputs"
MERGED_CSV = OUTPUT_DIR / "rednote_merged_analysis_ready.csv"
REPORT_JSON = OUTPUT_DIR / "merge_cleaning_report.json"

BASE_FIELDS = [
    "note_id",
    "title",
    "desc",
    "video_url",
    "time",
    "last_update_time",
    "user_id",
    "nickname",
    "liked_count",
    "collected_count",
    "comment_count",
    "share_count",
    "tag_list",
    "last_modify_ts",
    "note_url",
]

ADDED_FIELDS = [
    "source_file",
    "source_category",
    "source_row_number",
    "global_row_id",
    "liked_count_numeric",
    "collected_count_numeric",
    "comment_count_numeric",
    "share_count_numeric",
    "engagement_count",
    "log_engagement",
    "post_datetime_utc",
    "post_date",
    "post_year",
    "post_month",
    "analysis_text",
    "analysis_text_length",
    "ai_keyword_hits",
    "ai_keyword_groups",
    "ai_related",
    "duplicate_note_id",
]

AI_KEYWORD_GROUPS = {
    "core_ai": [
        "人工智能",
        "AI人工智能",
        "AI",
        "ai",
    ],
    "generative_ai": [
        "AIGC",
        "aigc",
        "生成式AI",
        "生成式人工智能",
        "ChatGPT",
        "chatgpt",
        "GPT",
        "GPT4",
        "大模型",
        "LLM",
    ],
    "ai_application": [
        "AI绘画",
        "Ai绘画",
        "ai绘画",
        "AI写作",
        "AI工具",
        "AI教程",
        "AI产品经理",
        "AI学习",
        "AI实战",
        "prompt",
        "Prompt",
        "提示词",
    ],
    "intelligent_system": [
        "机器学习",
        "深度学习",
        "自然语言处理",
        "NLP",
        "智能客服",
        "智能驾驶",
        "智能座舱",
        "机器人",
    ],
}


def source_category(path: Path) -> str:
    name = path.stem
    if name.startswith("Post-"):
        name = name[len("Post-") :]
    if name.endswith("_cleaned"):
        name = name[: -len("_cleaned")]
    return name


def parse_count(value: str) -> int:
    text = (value or "").strip().replace(",", "")
    if not text:
        return 0
    multiplier = 1
    if text.endswith("万"):
        multiplier = 10_000
        text = text[:-1]
    elif text.endswith("千"):
        multiplier = 1_000
        text = text[:-1]
    try:
        return int(round(float(text) * multiplier))
    except ValueError:
        digits = re.sub(r"[^\d.]", "", text)
        if not digits:
            return 0
        try:
            return int(round(float(digits) * multiplier))
        except ValueError:
            return 0


def parse_ms_datetime(value: str) -> dict[str, str]:
    text = (value or "").strip()
    if not text:
        return {"post_datetime_utc": "", "post_date": "", "post_year": "", "post_month": ""}
    try:
        timestamp = int(float(text))
    except ValueError:
        return {"post_datetime_utc": "", "post_date": "", "post_year": "", "post_month": ""}

    if timestamp > 10_000_000_000:
        dt = datetime.fromtimestamp(timestamp / 1000, tz=timezone.utc)
    else:
        dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)

    return {
        "post_datetime_utc": dt.isoformat(),
        "post_date": dt.date().isoformat(),
        "post_year": str(dt.year),
        "post_month": f"{dt.year}-{dt.month:02d}",
    }


def build_analysis_text(row: dict[str, str]) -> str:
    parts = [
        row.get("title", ""),
        row.get("desc", ""),
        row.get("tag_list", ""),
    ]
    text = " ".join(part.strip() for part in parts if part and part.strip())
    return re.sub(r"\s+", " ", text).strip()


def keyword_hits(text: str) -> tuple[str, str, str]:
    hits: list[str] = []
    groups: list[str] = []
    for group, keywords in AI_KEYWORD_GROUPS.items():
        group_hits = [kw for kw in keywords if kw in text]
        if group_hits:
            groups.append(group)
            hits.extend(group_hits)
    unique_hits = sorted(set(hits))
    unique_groups = sorted(set(groups))
    return (
        "|".join(unique_hits),
        "|".join(unique_groups),
        "true" if unique_hits else "false",
    )


def read_all_rows() -> tuple[list[dict[str, str]], Counter, Counter, dict[str, list[str]]]:
    rows: list[dict[str, str]] = []
    category_counts: Counter = Counter()
    file_counts: Counter = Counter()
    schema_mismatches: dict[str, list[str]] = {}
    note_ids: Counter = Counter()

    csv_files = sorted(INPUT_DIR.glob("*.csv"))
    global_row_id = 1

    for path in csv_files:
        category = source_category(path)
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fieldnames = reader.fieldnames or []
            if fieldnames != BASE_FIELDS:
                schema_mismatches[path.name] = fieldnames

            for source_row_number, row in enumerate(reader, start=2):
                normalized = {field: row.get(field, "") for field in BASE_FIELDS}
                normalized["source_file"] = path.name
                normalized["source_category"] = category
                normalized["source_row_number"] = str(source_row_number)
                normalized["global_row_id"] = str(global_row_id)

                analysis_text = build_analysis_text(normalized)
                liked = parse_count(normalized["liked_count"])
                collected = parse_count(normalized["collected_count"])
                comments = parse_count(normalized["comment_count"])
                shares = parse_count(normalized["share_count"])
                engagement = liked + shares
                hits, groups, ai_related = keyword_hits(analysis_text)

                normalized.update(
                    {
                        "liked_count_numeric": str(liked),
                        "collected_count_numeric": str(collected),
                        "comment_count_numeric": str(comments),
                        "share_count_numeric": str(shares),
                        "engagement_count": str(engagement),
                        "log_engagement": f"{math.log1p(liked) + math.log1p(shares):.6f}",
                        **parse_ms_datetime(normalized["time"]),
                        "analysis_text": analysis_text,
                        "analysis_text_length": str(len(analysis_text)),
                        "ai_keyword_hits": hits,
                        "ai_keyword_groups": groups,
                        "ai_related": ai_related,
                        "duplicate_note_id": "false",
                    }
                )

                rows.append(normalized)
                category_counts[category] += 1
                file_counts[path.name] += 1
                note_id = normalized["note_id"].strip()
                if note_id:
                    note_ids[note_id] += 1
                global_row_id += 1

    duplicate_ids = {note_id for note_id, count in note_ids.items() if count > 1}
    for row in rows:
        if row["note_id"].strip() in duplicate_ids:
            row["duplicate_note_id"] = "true"

    return rows, category_counts, file_counts, schema_mismatches


def main() -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    rows, category_counts, file_counts, schema_mismatches = read_all_rows()

    output_fields = BASE_FIELDS + ADDED_FIELDS
    with MERGED_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    duplicate_count = sum(1 for row in rows if row["duplicate_note_id"] == "true")
    ai_related_count = sum(1 for row in rows if row["ai_related"] == "true")
    report = {
        "input_directory": str(INPUT_DIR),
        "output_csv": str(MERGED_CSV),
        "source_files": dict(file_counts),
        "source_categories": dict(category_counts),
        "total_rows": len(rows),
        "added_fields": ADDED_FIELDS,
        "original_fields_preserved": BASE_FIELDS,
        "ai_related_rows": ai_related_count,
        "duplicate_note_id_rows_flagged_not_removed": duplicate_count,
        "schema_mismatches": schema_mismatches,
        "notes": [
            "Original CSV files were read only and not modified.",
            "Rows were not removed or deduplicated; duplicate note_id values are only flagged.",
            "Numeric counts and datetime fields are analysis-only derived fields.",
        ],
    }
    with REPORT_JSON.open("w", encoding="utf-8", newline="") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)

    print(f"Wrote {MERGED_CSV}")
    print(f"Wrote {REPORT_JSON}")
    print(f"Rows: {len(rows)}")
    print(f"AI-related rows: {ai_related_count}")
    print(f"Duplicate note_id rows flagged: {duplicate_count}")


if __name__ == "__main__":
    main()
