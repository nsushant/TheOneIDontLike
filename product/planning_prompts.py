"""Compact Gemini prompts for fresh campaign requests."""

import json


EXTRACT_RULES = """Extract additional decision rules from question and campaign brief.
Request fields are authoritative. Case budget, campaign budget and test allowance are separate caps. Keep additional timing rules. An undated condition is a caveat unless it blocks a valid plan. Never invent dates, values, costs or performance. A blank net value can be supplied later by a signed finance record visible at cutoff.
Give an exact source substring and source name for each instruction, restriction and parameter. Use allocation_constraints only for explicit placement restrictions or spend bounds. The engine already enforces approved scopes and signed limits. Preferences, calculations, evidence requests, comparisons and creative ideas are not allocation constraints. Use the named market/platform/ad, a quoted ad ID or a distinctive exact copy phrase when unambiguous. Give amounts only when stated. Report unsupported hard rules and conflicting interpretations as ambiguities. Flag only missing facts that block planning."""

VERIFY_RULES = """Independently compare the draft against the full question, campaign brief and authoritative request fields. Check for omitted or unsupported scope, spend, creative, timing and measurement rules. Verify outcome refinements, quotes, amounts and units. Treat case budget, campaign budget and test allowance as separate caps. Undated timing belongs in caveats unless it blocks planning. A blank net value can be filled from a signed finance record visible at cutoff.
PASS only when faithful and complete. REPAIR fixable errors, CLARIFY material missing or ambiguous facts, and FAIL unsupported output that cannot be repaired. Keep each issue under 20 words, identify its field, and cite at most three sources. Omitted draft sections have no entries."""

_INTERPRETATION_FIELDS = (
    "outcome_refinement", "instructions", "allocation_constraints", "objective_parameters",
    "caveats", "ambiguities", "required_missing_inputs",
)


def compact_planning_prompt(user_prompt: str, *, verification: bool) -> str:
    payload = json.loads(user_prompt)
    if verification:
        # Derived fields repeat the authoritative request. Empty draft sections
        # mean no entries and need no representation in the verifier prompt.
        proposed = payload["proposed_spec"]
        payload["proposed_spec"] = {
            field: proposed[field] for field in _INTERPRETATION_FIELDS if proposed.get(field)
        }
        payload.pop("deterministic_checks", None)
    payload["request_fields"] = {
        key: value for key, value in payload["request_fields"].items()
        if key not in {"case_id", "campaign_id", "as_of"} and value not in (None, "")
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
