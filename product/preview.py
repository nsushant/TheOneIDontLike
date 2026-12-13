"""Fictional request and scripted results for the standalone frontend preview."""

REQUEST = {
    "case_id": "preview-01",
    "campaign_id": "northline-launch",
    "question": (
        "We have $1,200 to promote Northline's spring collection in New York and Boston. "
        "Maximize confirmed purchases while keeping returns at or below 8%. "
        "Please send the plan by March 12, 2026 and suggest one opening hook to test."
    ),
    "as_of": "2026-03-10",
    "decision_deadline": "2026-03-12",
    "budget_usd": "1200",
    "objective": "max_confirmed_outcomes",
    "success_event": "confirmed purchase",
    "secondary_metric": "return rate",
    "secondary_operator": "<=",
    "secondary_limit_pct": "8",
    "outcome_value_usd": "",
    "incentive_cost_usd": "",
}

CONTEXT = {
    "case_id": REQUEST["case_id"], "campaign_id": REQUEST["campaign_id"],
    "as_of": REQUEST["as_of"], "synthetic": True,
    "summary": {
        "eligible_markets": 2, "total_markets": 2, "campaign_creatives": 2,
        "deliveries_visible": 2, "settled_outcomes": 1, "pending_outcomes": 1,
        "settled_secondary": 1, "pending_secondary": 0, "completed_comparisons": 0,
        "video_notes": 0,
    },
    "markets": [
        {"scope_id": "nyc", "country": "US", "region": "New York", "platform": "Meta",
         "eligible": True, "cap_usd": 800},
        {"scope_id": "bos", "country": "US", "region": "Boston", "platform": "Meta",
         "eligible": True, "cap_usd": 400},
    ],
    "creatives": [
        {"ad_id": "spring-video", "ad_source": "video", "brand": "Northline",
         "copy": "Take the long way home.", "cta": "Shop the collection", "media_path": None},
        {"ad_id": "spring-still", "ad_source": "image", "brand": "Northline",
         "copy": "The spring collection is here.", "cta": "Shop now", "media_path": None},
    ],
    "source_ids": {"delivery_ids": ["delivery-nyc", "delivery-bos"],
                   "settled_report_ids": ["purchases-nyc"], "pending_report_ids": ["purchases-bos"]},
    "evidence": {
        "settled": {
            "outcomes": [{"report_id": "purchases-nyc", "delivery_id": "delivery-nyc",
                          "event": "confirmed purchase", "count": 40, "settles_on": "2026-03-09"}],
            "secondary_metrics": [{"report_id": "returns-nyc", "delivery_id": "delivery-nyc",
                                   "metric": "return rate", "numerator": 2, "denominator": 40,
                                   "settles_on": "2026-03-09"}],
        },
        "pending": {
            "outcomes": [{"report_id": "purchases-bos", "delivery_id": "delivery-bos",
                          "event": "confirmed purchase", "count": None, "settles_on": "2026-03-13"}],
            "secondary_metrics": [],
        },
        "contextual": {"deliveries": [{"delivery_id": "delivery-nyc"}, {"delivery_id": "delivery-bos"}],
                       "comparisons": [], "ad_limits": [], "video_notes": []},
    },
}

PLAN = {
    "case_id": REQUEST["case_id"],
    "allocations_json": [{"ad_variant_id": "spring-video", "scope": {"scope_id": "nyc"},
                          "allocation_usd": 800}],
    "unallocated_budget_usd": "400.00",
    "decision_metrics_json": [{
        "ad_variant_id": "spring-video", "scope": {"scope_id": "nyc"},
        "primary": {"name": "confirmed purchases", "status": "confirmed", "value": 40},
        "secondary": {"name": "return rate", "status": "confirmed", "value": 5,
                      "limit_pct": 8, "limit_met": True},
    }],
    "creative_recommendations_json": [{
        "action": "edit", "ad_variant_id": "spring-video", "element": "Opening line",
        "reference": "Take the long way home.", "proposed_change": "Try a collection-first opening line.",
        "reason": "Test whether viewers respond better when the product is named up front.",
    }],
    "comparisons_json": [{
        "status": "proposed", "arms": ["Original opening", "Collection-first opening"],
        "changed_element": "Opening line only", "held_fixed": "Footage, CTA, audience, and placement",
        "decision_rule": "Use the new opening if it improves confirmed purchases at equal spend while keeping returns at or below 8%.",
    }],
    "evidence_refs_json": [
        {"source_id": "purchases-nyc", "detail": "40 confirmed purchases in New York."},
        {"source_id": "returns-nyc", "detail": "New York observed return rate was 5%."},
        {"source_id": "purchases-bos", "detail": "Boston purchases were pending at the cutoff."},
    ],
    "rationale": "Fund New York up to its $800 cap. Hold $400 while the Boston purchase report settles.",
}
