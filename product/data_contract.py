"""Validate the account-scoped CSV bundle before any records are imported."""
from __future__ import annotations

import csv
import io
import json
import math
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping


TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "campaigns.csv": ("account_id", "campaign_id", "client_name", "timezone", "status"),
    "campaign_briefs.csv": ("account_id", "campaign_id", "brief_markdown", "reported_on", "effective_on", "source_id"),
    "ads.csv": ("account_id", "ad_id", "campaign_id", "ad_source", "brand", "ad_copy", "cta", "media_path"),
    "placements.csv": ("account_id", "scope_id", "campaign_id", "eligible", "reported_on", "country", "region",
                       "audience", "platform", "channel", "device", "os", "language", "age_band",
                       "max_spend_usd", "effective_on"),
    "deliveries.csv": ("account_id", "delivery_id", "scope_id", "ad_id", "delivery_date", "spend_usd",
                       "impressions", "clicks", "interactions", "video_starts"),
    "outcomes.csv": ("account_id", "report_id", "delivery_id", "event", "stage", "reported_on", "count",
                     "settles_on", "measurement_definition"),
    "secondary_metrics.csv": ("account_id", "report_id", "delivery_id", "metric", "reported_on", "numerator",
                              "denominator", "window_days", "settles_on"),
    "ad_limits.csv": ("account_id", "limit_id", "scope_id", "reported_on", "ad_id", "max_spend_usd",
                      "remaining_capacity", "effective_on", "reason"),
    "ab_test_assignments.csv": ("account_id", "comparison_id", "arm_id", "delivery_id", "reported_on",
                                "assignment_method", "changed_element", "held_fixed"),
    "video_segments.csv": ("account_id", "segment_report_id", "delivery_id", "segment_start_ms", "segment_end_ms",
                           "reported_on", "playbacks_at_start", "playbacks_at_end", "cta_clicks"),
}
REQUIRED_COLUMNS = {
    "campaigns.csv": ("account_id", "campaign_id", "client_name"),
    "campaign_briefs.csv": ("account_id", "campaign_id", "brief_markdown", "reported_on"),
    "ads.csv": ("account_id", "ad_id", "campaign_id", "ad_source", "brand"),
    "placements.csv": ("account_id", "scope_id", "campaign_id", "eligible", "reported_on"),
    "deliveries.csv": ("account_id", "delivery_id", "scope_id", "ad_id", "delivery_date", "spend_usd"),
    "outcomes.csv": ("account_id", "report_id", "delivery_id", "event", "stage", "reported_on"),
    "secondary_metrics.csv": ("account_id", "report_id", "delivery_id", "metric", "reported_on"),
    "ad_limits.csv": ("account_id", "limit_id", "reported_on"),
    "ab_test_assignments.csv": ("account_id", "comparison_id", "arm_id", "delivery_id", "reported_on"),
    "video_segments.csv": ("account_id", "segment_report_id", "delivery_id", "segment_start_ms", "segment_end_ms", "reported_on"),
}
DATE_COLUMNS = {"reported_on", "effective_on", "delivery_date", "settles_on", "exported_at"}
NUMERIC_COLUMNS = {"spend_usd", "max_spend_usd", "remaining_capacity", "count", "numerator", "denominator",
                   "window_days", "segment_start_ms", "segment_end_ms", "playbacks_at_start", "playbacks_at_end",
                   "cta_clicks", "impressions", "clicks", "interactions", "video_starts"}
UNIQUE_KEYS = {
    "campaigns.csv": ("account_id", "campaign_id"), "ads.csv": ("account_id", "ad_id"),
    "placements.csv": ("account_id", "scope_id"), "deliveries.csv": ("account_id", "delivery_id"),
    "outcomes.csv": ("account_id", "report_id"), "secondary_metrics.csv": ("account_id", "report_id"),
    "ad_limits.csv": ("account_id", "limit_id"),
    "ab_test_assignments.csv": ("account_id", "comparison_id", "arm_id", "delivery_id"),
    "video_segments.csv": ("account_id", "segment_report_id"),
}
MAX_ARCHIVE_BYTES = 250 * 1024 * 1024
MAX_ROWS_PER_TABLE = 2_000_000


@dataclass(frozen=True)
class ImportReport:
    status: str
    account_id: str | None
    row_counts: Mapping[str, int]
    errors: tuple[str, ...]
    warnings: tuple[str, ...]


def _read_bundle(source: str | Path) -> tuple[dict[str, bytes], list[str]]:
    path = Path(source)
    if path.is_dir():
        files = {}
        for item in path.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(path).as_posix()
            if rel == "manifest.json" or rel.endswith(".csv") or rel.startswith("assets/"):
                files[rel] = item.read_bytes()
        return files, []
    if not path.is_file() or path.suffix.casefold() != ".zip":
        return {}, ["Upload a directory or .zip bundle."]
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        return {}, ["Archive exceeds the 250 MiB pilot limit."]
    files: dict[str, bytes] = {}
    errors = []
    try:
        with zipfile.ZipFile(path) as archive:
            total_uncompressed = 0
            for entry in archive.infolist():
                name = entry.filename.replace("\\", "/")
                if entry.is_dir():
                    continue
                if name.startswith("/") or ".." in Path(name).parts:
                    errors.append(f"Unsafe archive path: {name[:120]}")
                    continue
                total_uncompressed += entry.file_size
                if total_uncompressed > MAX_ARCHIVE_BYTES:
                    errors.append("Uncompressed archive exceeds the 250 MiB pilot limit.")
                    break
                if name == "manifest.json" or name in TABLE_COLUMNS or name.startswith("assets/"):
                    if name in files:
                        errors.append(f"Duplicate file in archive: {name[:120]}")
                        continue
                    files[name] = archive.read(entry)
                else:
                    errors.append(f"Unexpected file in bundle: {name[:120]}")
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        return {}, [f"Could not read the CSV archive ({type(exc).__name__})."]
    return files, errors


def _csv_rows(name: str, content: bytes, errors: list[str]) -> list[dict[str, str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        errors.append(f"{name}: expected UTF-8 CSV.")
        return []
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = reader.fieldnames or []
    missing = [field for field in REQUIRED_COLUMNS[name] if field not in header]
    extra = [field for field in header if field not in TABLE_COLUMNS[name]]
    if missing:
        errors.append(f"{name}: missing columns {', '.join(missing)}.")
    if extra:
        errors.append(f"{name}: unknown columns {', '.join(extra[:8])}.")
    rows = list(reader)
    if len(rows) > MAX_ROWS_PER_TABLE:
        errors.append(f"{name}: exceeds {MAX_ROWS_PER_TABLE:,} rows.")
        return rows[:MAX_ROWS_PER_TABLE]
    for row_number, row in enumerate(rows, start=2):
        for field in REQUIRED_COLUMNS[name]:
            if row.get(field) is None or not row[field].strip():
                errors.append(f"{name}:{row_number}: {field} is required.")
                if len(errors) >= 100:
                    return rows
        for field in DATE_COLUMNS.intersection(header):
            value = (row.get(field) or "").strip()
            if value:
                try:
                    date.fromisoformat(value[:10])
                    if len(value) > 10:
                        datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    errors.append(f"{name}:{row_number}: {field} must be ISO-8601.")
        for field in NUMERIC_COLUMNS.intersection(header):
            value = (row.get(field) or "").strip()
            if value:
                try:
                    number = float(value)
                    if not math.isfinite(number) or number < 0:
                        errors.append(f"{name}:{row_number}: {field} cannot be negative.")
                except ValueError:
                    errors.append(f"{name}:{row_number}: {field} must be numeric.")
        if name == "ads.csv" and row.get("ad_source") not in {"campaign", "peer"}:
            errors.append(f"{name}:{row_number}: ad_source must be campaign or peer.")
        if name == "placements.csv" and row.get("eligible") not in {"0", "1", "true", "false", "TRUE", "FALSE"}:
            errors.append(f"{name}:{row_number}: eligible must be 0/1 or true/false.")
    return rows


def validate_bundle(source: str | Path) -> ImportReport:
    """Validate shape, account boundaries, IDs, and row relationships without importing data."""
    files, errors = _read_bundle(source)
    warnings: list[str] = []
    try:
        manifest = json.loads(files.get("manifest.json", b"{}"))
    except (ValueError, TypeError):
        manifest = {}
        errors.append("manifest.json: invalid JSON.")
    if manifest.get("schema_version") != 1:
        errors.append("manifest.json: schema_version must be 1.")
    account_id = str(manifest.get("account_id") or "").strip() or None
    if not account_id:
        errors.append("manifest.json: account_id is required.")
    if manifest.get("currency") != "USD":
        errors.append("manifest.json: currency must be USD for the first pilot.")
    for required in ("exported_at", "source_system"):
        if not manifest.get(required):
            errors.append(f"manifest.json: {required} is required.")
    if manifest.get("exported_at"):
        try:
            datetime.fromisoformat(str(manifest["exported_at"]).replace("Z", "+00:00"))
        except ValueError:
            errors.append("manifest.json: exported_at must be an ISO-8601 timestamp.")
    tables: dict[str, list[dict[str, str]]] = {}
    for name in TABLE_COLUMNS:
        if name not in files:
            errors.append(f"Missing required file {name}.")
            tables[name] = []
        else:
            tables[name] = _csv_rows(name, files[name], errors)
    counts = {name: len(rows) for name, rows in tables.items()}
    for name, rows in tables.items():
        if rows:
            mismatched = sum(1 for row in rows if row.get("account_id") != account_id)
            if mismatched:
                errors.append(f"{name}: {mismatched} row(s) have an account_id that differs from the manifest.")
        key = UNIQUE_KEYS.get(name)
        if key:
            seen = set()
            duplicates = 0
            for row in rows:
                value = tuple(row.get(field, "") for field in key)
                if value in seen:
                    duplicates += 1
                seen.add(value)
            if duplicates:
                errors.append(f"{name}: {duplicates} duplicate primary-key row(s).")
    def values(file: str, column: str) -> set[str]:
        return {row.get(column, "") for row in tables[file] if row.get(column, "")}
    campaigns, ads, scopes, deliveries = (values("campaigns.csv", "campaign_id"), values("ads.csv", "ad_id"),
                                           values("placements.csv", "scope_id"), values("deliveries.csv", "delivery_id"))
    for name, column in (("campaign_briefs.csv", "campaign_id"), ("ads.csv", "campaign_id"), ("placements.csv", "campaign_id")):
        missing = sum(1 for row in tables[name] if row.get(column) and row[column] not in campaigns)
        if missing:
            errors.append(f"{name}: {missing} row(s) reference an unknown campaign_id.")
    for name, column in (("outcomes.csv", "delivery_id"), ("secondary_metrics.csv", "delivery_id"),
                         ("ab_test_assignments.csv", "delivery_id"), ("video_segments.csv", "delivery_id")):
        missing = sum(1 for row in tables[name] if row.get(column) and row[column] not in deliveries)
        if missing:
            errors.append(f"{name}: {missing} row(s) reference an unknown delivery_id.")
    for row in tables["deliveries.csv"]:
        if row.get("scope_id") and row["scope_id"] not in scopes:
            errors.append("deliveries.csv: one or more scope_id values are unknown.")
            break
        if row.get("ad_id") and row["ad_id"] not in ads:
            errors.append("deliveries.csv: one or more ad_id values are unknown.")
            break
    for row in tables["ad_limits.csv"]:
        if not row.get("scope_id") and not row.get("ad_id"):
            errors.append("ad_limits.csv: each limit needs a scope_id, an ad_id, or both.")
            break
        if row.get("scope_id") and row["scope_id"] not in scopes:
            errors.append("ad_limits.csv: one or more scope_id values are unknown.")
        if row.get("ad_id") and row["ad_id"] not in ads:
            errors.append("ad_limits.csv: one or more ad_id values are unknown.")
            break
    for row in tables["video_segments.csv"]:
        if row.get("segment_start_ms") and row.get("segment_end_ms") and float(row["segment_end_ms"]) <= float(row["segment_start_ms"]):
            errors.append("video_segments.csv: segment_end_ms must be greater than segment_start_ms.")
            break
    for comparison_id in values("ab_test_assignments.csv", "comparison_id"):
        arms = {row.get("arm_id") for row in tables["ab_test_assignments.csv"] if row.get("comparison_id") == comparison_id}
        if len(arms) < 2:
            errors.append(f"ab_test_assignments.csv: comparison {comparison_id} needs at least two arms.")
    assets = {name for name in files if name.startswith("assets/")}
    missing_assets = [row.get("media_path", "") for row in tables["ads.csv"]
                      if row.get("media_path") and f"assets/{row['media_path'].removeprefix('assets/')}" not in assets]
    if missing_assets:
        warnings.append(f"{len(missing_assets)} creative asset path(s) are not present in the bundle.")
    if not tables["placements.csv"]:
        warnings.append("No placements are present; the planner cannot make an allocation.")
    return ImportReport("READY" if not errors else "INVALID", account_id, counts,
                        tuple(errors[:100]), tuple(warnings))
