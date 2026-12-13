# Agency campaign-data contract, version 1

For the first agency pilot, every connector should map to the same account-scoped export. A CSV ZIP can be uploaded directly; a warehouse adapter can emit the same tables. The planner must not accept platform-specific source data until it has been normalized and checked.

## Bundle layout

```text
campaign-data.zip
├── manifest.json
├── campaigns.csv
├── campaign_briefs.csv
├── ads.csv
├── placements.csv
├── deliveries.csv
├── outcomes.csv
├── secondary_metrics.csv
├── ad_limits.csv
├── ab_test_assignments.csv
├── video_segments.csv
└── assets/                 # optional image/video files referenced by ads.csv
```

CSV files use UTF-8, a header row, ISO-8601 dates/timestamps, and decimal numeric values with `.` as the decimal separator. The first pilot uses USD; imports in another currency must be converted upstream and identified in `manifest.json`. Empty measurements stay blank, never zero-filled.

## Manifest

Required keys: `schema_version` (`1`), `account_id`, `currency` (`USD` for the pilot), `exported_at`, and `source_system`. Every row includes the same `account_id`; the application assigns each account an internal tenant ID and never trusts a tenant ID in an uploaded file.

## Table columns

All tables require `account_id`. Other required columns are listed first; remaining columns may be blank only where the record is genuinely unavailable.

| File | Required columns | Optional/context columns |
| --- | --- | --- |
| `campaigns.csv` | `campaign_id`, `client_name` | `timezone`, `status` |
| `campaign_briefs.csv` | `campaign_id`, `brief_markdown`, `reported_on` | `effective_on`, `source_id` |
| `ads.csv` | `ad_id`, `campaign_id`, `ad_source`, `brand` | `ad_copy`, `cta`, `media_path` |
| `placements.csv` | `scope_id`, `campaign_id`, `eligible`, `reported_on` | `country`, `region`, `audience`, `platform`, `channel`, `device`, `os`, `language`, `age_band`, `max_spend_usd`, `effective_on` |
| `deliveries.csv` | `delivery_id`, `scope_id`, `ad_id`, `delivery_date`, `spend_usd` | `impressions`, `clicks`, `interactions`, `video_starts` |
| `outcomes.csv` | `report_id`, `delivery_id`, `event`, `stage`, `reported_on` | `count`, `settles_on`, `measurement_definition` |
| `secondary_metrics.csv` | `report_id`, `delivery_id`, `metric`, `reported_on` | `numerator`, `denominator`, `window_days`, `settles_on` |
| `ad_limits.csv` | `limit_id`, `reported_on` | `scope_id`, `ad_id`, `max_spend_usd`, `remaining_capacity`, `effective_on`, `reason` |
| `ab_test_assignments.csv` | `comparison_id`, `arm_id`, `delivery_id`, `reported_on` | `assignment_method`, `changed_element`, `held_fixed` |
| `video_segments.csv` | `segment_report_id`, `delivery_id`, `segment_start_ms`, `segment_end_ms`, `reported_on` | `playbacks_at_start`, `playbacks_at_end`, `cta_clicks` |

`placements.csv` is campaign-level and time-versioned. Unlike the challenge fixture, it does not depend on a pre-existing request `case_id`; this lets an email create a new decision while reusing the campaign’s currently approved scopes. Every report has both a publication time (`reported_on`) and, where applicable, a settlement time (`settles_on`). A request cutoff filters by publication and settlement dates before retrieval.

`ad_source` is `campaign` or `peer`. Every delivery references one ad and one placement. Each outcome is keyed to its delivery and event/stage; each secondary metric is keyed to its delivery and measurement window. A/B rows map each delivery to exactly one arm. Video times are milliseconds from the original asset. `media_path` is relative to the bundle root and may not escape `assets/`.

Each ad limit applies to at least one `scope_id` or `ad_id`; provide both when a limit is specific to an ad in a placement.

## Import checks

Before data becomes queryable, validate required files and columns, account consistency, unique IDs, foreign keys, ISO dates, numeric ranges, supported scope eligibility, A/B arm coverage, and asset paths. Return row counts and a short list of errors with file and row number. Reject invalid relationships; do not silently drop records or coerce missing values into zeros.

This is a proposed customer-data contract for a later connector milestone. The current demo does not accept uploads and does not import these files: it uses the challenge SQLite databases only as synthetic data via the read-only as-of query agent. Warehouse integrations should eventually map into this contract and pass equivalent validation before any account data reaches the planner.
