"""Low-cost, source-grounded extraction for pasted client emails."""
from __future__ import annotations

import math
from typing import Any

from .gemini import configured_model, generate_json
from .model_usage import ModelUsage


INTAKE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision_deadline": {"type": ["string", "null"]},
        "budget_usd": {"type": ["number", "null"]},
        "objective": {"type": ["string", "null"], "enum": [
            "cost_per_outcome", "max_confirmed_outcomes", "net_value", None]},
        "success_event": {"type": ["string", "null"]},
        "outcome_value_usd": {"type": ["number", "null"]},
        "incentive_cost_usd": {"type": ["number", "null"]},
        "secondary_metric": {"type": ["string", "null"]},
        "secondary_operator": {"type": ["string", "null"], "enum": ["<", "<=", ">", ">=", None]},
        "secondary_limit_pct": {"type": ["number", "null"]},
        "field_evidence": {"type": "array", "items": {"type": "object", "properties": {
            "field": {"type": "string"}, "quote": {"type": "string"},
        }, "required": ["field", "quote"], "additionalProperties": False}},
        "constraints_and_preferences": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["hard_constraint", "preference", "creative_request", "test_request", "timing", "other"]},
            "summary": {"type": "string"}, "quote": {"type": "string"},
        }, "required": ["kind", "summary", "quote"], "additionalProperties": False}},
        "ambiguities": {"type": "array", "items": {"type": "string"}},
        "missing_fields": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["decision_deadline", "budget_usd", "objective", "success_event", "outcome_value_usd",
                 "incentive_cost_usd", "secondary_metric", "secondary_operator", "secondary_limit_pct",
                 "field_evidence", "constraints_and_preferences", "ambiguities", "missing_fields"],
    "additionalProperties": False,
}

INTAKE_PROMPT = """Extract a marketing budget request from the client's email.
Return only facts explicit in the email. Preserve exact metric and qualifying-outcome definitions. Never infer a missing date, dollar amount, metric, limit, or constraint. Use null and list the field in missing_fields when absent. Map the objective only to cost_per_outcome, max_confirmed_outcomes, or net_value when the email clearly states that objective; otherwise use null. For each non-null value, provide a verbatim exact substring as field_evidence. Classify requests as hard_constraint, preference, creative_request, test_request, timing, or other; do not turn preferences into hard constraints. Surface conflicts in ambiguities. The user will review and correct this draft before any allocation is run."""

REQUIRED_FIELDS = (
    "decision_deadline", "budget_usd", "objective", "success_event", "secondary_metric",
    "secondary_operator", "secondary_limit_pct",
)


def local_draft(sample: dict[str, str] | None = None, *, model: str | None = None) -> dict[str, Any]:
    fields = (*REQUIRED_FIELDS, "outcome_value_usd", "incentive_cost_usd")
    values = {field: (sample or {}).get(field) or None for field in fields}
    return {
        **values, "source": "sample_fields" if sample else "manual",
        "field_evidence": [], "constraints_and_preferences": [], "ambiguities": [],
        "missing_fields": [field for field in REQUIRED_FIELDS if values[field] is None],
        "source_quotes_valid": True, "ready_for_review": True,
        "model": model or configured_model(), "usage": {"input_tokens": 0, "output_tokens": 0},
    }


def extract_email(email: str, *, model: str | None = None) -> dict[str, Any]:
    """Extract one reviewable request draft. This function is called only on user action."""
    if not isinstance(email, str) or not email.strip():
        raise ValueError("Paste the client's email first.")
    if len(email) > 40_000:
        raise ValueError("Email is too long; limit it to 40,000 characters.")
    model_name = model or configured_model()
    ledger = ModelUsage(call_limit=1, output_limit=2200)
    parsed, usage = generate_json(
        system_prompt=INTAKE_PROMPT,
        user_prompt=email,
        schema=INTAKE_SCHEMA,
        model=model_name,
        ledger=ledger,
    )
    field_evidence = parsed.get("field_evidence", [])
    source_quotes = [row.get("quote", "") for row in field_evidence]
    source_quotes.extend(row.get("quote", "") for row in parsed.get("constraints_and_preferences", []))
    invalid_quotes = [quote for quote in source_quotes if not quote or quote not in email]
    supported_fields = {row.get("field") for row in field_evidence if row.get("quote") in email}
    populated_fields = {field for field in REQUIRED_FIELDS if parsed.get(field) is not None}
    populated_fields.update(field for field in ("outcome_value_usd", "incentive_cost_usd") if parsed.get(field) is not None)
    unsupported_fields = sorted(populated_fields - supported_fields)
    missing = list(parsed.get("missing_fields", []))
    for field in REQUIRED_FIELDS:
        if parsed.get(field) is None and field not in missing:
            missing.append(field)
    parsed["missing_fields"] = missing
    parsed["source_quotes_valid"] = not invalid_quotes and not unsupported_fields
    parsed["model"] = model_name
    parsed["usage"] = usage
    parsed["model_usage"] = ledger.summary()
    parsed["ready_for_review"] = not invalid_quotes and not unsupported_fields
    if invalid_quotes or unsupported_fields:
        issue = "One or more quoted evidence spans did not match the email exactly; correct or remove those fields before planning." if invalid_quotes else \
            "Some extracted values have no exact supporting quote; verify them against the email before planning: " + ", ".join(unsupported_fields)
        parsed["ambiguities"] = list(parsed.get("ambiguities", [])) + [
            issue
        ]
    return parsed


def validate_reviewed_request(fields: dict[str, Any], email: str) -> list[str]:
    """Deterministic checks applied after the user edits the extracted draft."""
    errors = []
    if fields.get("objective") not in {"cost_per_outcome", "max_confirmed_outcomes", "net_value"}:
        errors.append("Choose a supported objective.")
    if not fields.get("success_event"):
        errors.append("Add the qualifying outcome.")
    if not fields.get("secondary_metric"):
        errors.append("Add the secondary metric.")
    if fields.get("secondary_operator") not in {"<", "<=", ">", ">="}:
        errors.append("Choose a secondary-metric comparison operator.")
    if fields.get("secondary_limit_pct") is None:
        errors.append("Add the secondary-metric limit.")
    try:
        budget = float(fields.get("budget_usd"))
        if not math.isfinite(budget) or budget < 0:
            errors.append("Budget must be a finite, nonnegative amount.")
    except (TypeError, ValueError):
        errors.append("Add a valid budget in USD.")
    try:
        limit = float(fields.get("secondary_limit_pct"))
        if not math.isfinite(limit) or not 0 <= limit <= 100:
            errors.append("Secondary-metric limit must be between 0 and 100 percent.")
    except (TypeError, ValueError):
        if fields.get("secondary_limit_pct") is not None:
            errors.append("Secondary-metric limit must be a number.")
    for key in ("outcome_value_usd", "incentive_cost_usd"):
        value = fields.get(key)
        if value is not None:
            try:
                if not math.isfinite(float(value)) or float(value) < 0:
                    errors.append(f"{field_label(key)} must be finite and nonnegative.")
            except (TypeError, ValueError):
                errors.append(f"{field_label(key)} must be a number.")
    try:
        from datetime import date
        date.fromisoformat(str(fields.get("decision_deadline")))
    except (TypeError, ValueError):
        errors.append("Add the decision deadline in YYYY-MM-DD format.")
    if not email.strip():
        errors.append("Email text is missing.")
    return errors


def field_label(name: str) -> str:
    return {"outcome_value_usd": "Outcome value", "incentive_cost_usd": "Incentive cost"}.get(name, name)
