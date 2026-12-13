"""Local web prototype: email intake, human review, and campaign plan generation."""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys
import tempfile
from io import StringIO
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from product import preview
from product.gemini import GeminiAPIError, GeminiJsonModel, api_key_present, configured_model
from product.intake import extract_email, local_draft, validate_reviewed_request
from product.model_usage import ModelUsage

PRODUCT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENGINE_ROOT = PRODUCT_ROOT.parent / "hackerrank-orchestrate-december26"
ENGINE_ROOT = Path(os.environ.get("CAMPAIGN_ENGINE_ROOT", DEFAULT_ENGINE_ROOT)).resolve()
DATASET = ENGINE_ROOT / "dataset"
REQUESTS = DATASET / "marketing_requests.csv"
SAMPLE_REQUESTS = DATASET / "sample_marketing_requests.csv"
ENGINE_MODE = os.environ.get(
    "FIELDNOTE_MODE", "engine" if ENGINE_ROOT.is_dir() or "CAMPAIGN_ENGINE_ROOT" in os.environ else "preview"
)
if ENGINE_MODE not in {"engine", "preview"}:
    raise RuntimeError("FIELDNOTE_MODE must be 'engine' or 'preview'.")
PREVIEW_MODE = ENGINE_MODE == "preview"

if not PREVIEW_MODE:
    engine_spec = importlib.util.spec_from_file_location(
        "campaign_engine", ENGINE_ROOT / "code" / "__init__.py",
        submodule_search_locations=[str(ENGINE_ROOT / "code")],
    )
    if engine_spec is None or engine_spec.loader is None:
        raise RuntimeError(f"Campaign engine package is missing at {ENGINE_ROOT / 'code'}")
    engine_package = importlib.util.module_from_spec(engine_spec)
    sys.modules[engine_spec.name] = engine_package
    engine_spec.loader.exec_module(engine_package)
    from campaign_engine.output_builder import OUTPUT_COLUMNS
    from campaign_engine.pipeline import PipelineResult, run_pipeline

app = FastAPI(title="Campaign Planner", version="0.1.0")
app.mount("/static", StaticFiles(directory=PRODUCT_ROOT / "product" / "static"), name="static")
if not PREVIEW_MODE:
    app.mount("/demo-media", StaticFiles(directory=DATASET / "media"), name="demo-media")


class IntakeBody(BaseModel):
    email: str = Field(min_length=10, max_length=40_000)
    evidence_case_id: str
    as_of: str
    manual: bool = False


class PlanBody(BaseModel):
    email: str = Field(min_length=10, max_length=40_000)
    evidence_case_id: str
    as_of: str
    fields: dict[str, Any]
    approve_for_planning: bool = False


def load_demo_requests() -> list[dict[str, str]]:
    """Load exactly the sample requests exposed by the UI and valid for demo scopes."""
    if PREVIEW_MODE:
        return [preview.REQUEST]
    if not SAMPLE_REQUESTS.is_file():
        raise HTTPException(503, "Demo data is not configured. Set CAMPAIGN_ENGINE_ROOT to a supported data package.")
    with SAMPLE_REQUESTS.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def model_pair(model_name: str, ledger: ModelUsage):
    return (GeminiJsonModel(model_name, ledger=ledger, stage="extractor"),
            GeminiJsonModel(model_name, ledger=ledger, stage="verifier"))


def model_error_detail(exc: Exception) -> tuple[int, str]:
    """Give useful API diagnostics without returning credentials or prompt contents."""
    status = getattr(exc, "status_code", None)
    if status == 401:
        return 503, "The Gemini API key was rejected. Check GEMINI_API_KEY in the server terminal."
    if status == 403:
        return 503, "This Gemini key cannot use the configured model. Check the project's API access."
    if status == 404:
        return 503, (f"Gemini model {configured_model()} is unavailable to this key. "
                     "The demo will not make another model call automatically; try GEMINI_MODEL=gemini-3.1-flash-lite and restart if needed.")
    if status == 429:
        return 503, "Gemini free-tier rate or quota limit reached. Wait for quota reset; the demo will not switch to a paid model."
    if status == 400:
        return 502, "Gemini rejected the structured request. Check the server log."
    if getattr(exc, "reason", None) == "connection_error":
        return 503, "The server could not reach Gemini. Check the connection and retry."
    if getattr(exc, "reason", None) == "missing_key":
        return 503, "GEMINI_API_KEY is missing from the server process."
    if getattr(exc, "reason", None) == "budget_exhausted":
        return 503, "This request reached its AI call or output budget."
    return 502, f"Gemini request failed ({exc.__class__.__name__}). Check the server log."


@app.get("/")
def home():
    return FileResponse(PRODUCT_ROOT / "product" / "static" / "index.html")


@app.get("/agency-worktable.png")
def agency_worktable():
    """Serve the hero asset at the same relative path as a local HTML preview."""
    return FileResponse(PRODUCT_ROOT / "product" / "static" / "agency-worktable.png")


@app.get("/api/health")
def health():
    return {"status": "ok", "product": "Campaign Planner", "mode": ENGINE_MODE,
            "engine_data_available": not PREVIEW_MODE and REQUESTS.is_file(),
            "model": "Sample data" if PREVIEW_MODE else configured_model(),
            "api_key_configured": not PREVIEW_MODE and api_key_present(),
            "provider": "fixture" if PREVIEW_MODE else "gemini"}


@app.get("/api/demo-cases")
def demo_cases():
    """Return realistic sample requests backed by the synthetic SQLite fixture."""
    if not PREVIEW_MODE and not SAMPLE_REQUESTS.is_file():
        return {"mode": "synthetic_demo", "cases": []}
    rows = load_demo_requests()
    return {"mode": "synthetic_demo", "notice": "Synthetic campaign scenarios; no customer data.",
            "cases": [{"case_id": row["case_id"], "campaign_id": row["campaign_id"],
                       "as_of": row["as_of"], "objective": row["objective"],
                       "budget_usd": row["budget_usd"], "decision_deadline": row["decision_deadline"],
                       "question": row["question"]} for row in rows]}


@app.get("/api/demo-context")
def demo_context(case_id: str, as_of: str):
    """Summarize the selected scenario's SQLite evidence at the requested cutoff."""
    try:
        cutoff = date.fromisoformat(as_of)
    except ValueError as exc:
        raise HTTPException(422, "Decision cutoff must use YYYY-MM-DD.") from exc
    cases = {item["case_id"]: item for item in demo_cases()["cases"]}
    scenario = cases.get(case_id)
    if scenario is None:
        raise HTTPException(404, "Choose a supplied synthetic scenario.")
    if cutoff.isoformat() != as_of:
        raise HTTPException(422, "Decision cutoff must use YYYY-MM-DD.")
    if PREVIEW_MODE:
        validate_preview_cutoff(as_of)
        return preview.CONTEXT
    from campaign_engine.database_view import gets_ads_as_of
    view = gets_ads_as_of(cutoff, DATASET)
    scopes = [row for row in view["contextual"]["case_scopes"] if row.get("case_id") == case_id]
    campaign_ads = [row for row in view["contextual"]["ads"]
                    if row.get("campaign_id") == scenario["campaign_id"]]
    ad_ids = {row["ad_id"] for row in campaign_ads}
    deliveries = [row for row in view["contextual"]["delivery_report"] if row.get("ad_id") in ad_ids]
    delivery_ids = {row["delivery_id"] for row in deliveries}
    settled = view["settled"]["outcome_reports"]
    pending = view["pending"]["outcome_reports"]
    secondary_settled = view["settled"]["secondary_reports"]
    secondary_pending = view["pending"]["secondary_reports"]
    contextual = view["contextual"]
    relevant = lambda rows: [row for row in rows if row.get("delivery_id") in delivery_ids]
    return {
        "case_id": case_id, "campaign_id": scenario["campaign_id"], "as_of": view["as_of"],
        "synthetic": True,
        "summary": {"eligible_markets": sum(bool(row.get("eligible")) for row in scopes),
                    "total_markets": len(scopes), "campaign_creatives": len(ad_ids),
                    "deliveries_visible": len(deliveries),
                    "settled_outcomes": sum(row.get("delivery_id") in delivery_ids for row in settled),
                    "pending_outcomes": sum(row.get("delivery_id") in delivery_ids for row in pending),
                    "settled_secondary": sum(row.get("delivery_id") in delivery_ids for row in secondary_settled),
                    "pending_secondary": sum(row.get("delivery_id") in delivery_ids for row in secondary_pending),
                    "completed_comparisons": len({row.get("comparison_id") for row in contextual["ab_tests"]
                                                   if row.get("delivery_id") in delivery_ids}),
                    "video_notes": sum(row.get("delivery_id") in delivery_ids for row in contextual["video_segment_metrics"])},
        "markets": [{"scope_id": row["scope_id"], "country": row.get("country"),
                     "region": row.get("region"), "platform": row.get("platform"),
                     "eligible": bool(row.get("eligible")), "cap_usd": row.get("max_spend_usd")}
                    for row in scopes],
        "creatives": [{"ad_id": row["ad_id"], "ad_source": row.get("ad_source"),
                       "brand": row.get("brand"), "copy": row.get("ad_copy"), "cta": row.get("cta"),
                       "media_path": row.get("media_path")}
                      for row in campaign_ads],
        "source_ids": {"delivery_ids": [row["delivery_id"] for row in deliveries],
                       "settled_report_ids": [row["report_id"] for row in settled if row.get("delivery_id") in delivery_ids],
                       "pending_report_ids": [row["report_id"] for row in pending if row.get("delivery_id") in delivery_ids]},
        "evidence": {"settled": {"outcomes": relevant(settled), "secondary_metrics": relevant(secondary_settled)},
                     "pending": {"outcomes": relevant(pending), "secondary_metrics": relevant(secondary_pending)},
                     "contextual": {"deliveries": deliveries,
                                    "comparisons": relevant(contextual["ab_tests"]),
                                    "ad_limits": [row for row in contextual["ad_limits"] if row.get("ad_id") in ad_ids],
                                    "video_notes": relevant(contextual["video_segment_metrics"])}},
    }


@app.post("/api/extract")
def extract(body: IntakeBody):
    sample = next((row for row in load_demo_requests() if row["case_id"] == body.evidence_case_id), None)
    if sample is None:
        raise HTTPException(422, "Choose a valid demo evidence case.")
    try:
        date.fromisoformat(body.as_of)
    except ValueError as exc:
        raise HTTPException(422, "Decision cutoff must use YYYY-MM-DD.") from exc
    try:
        if PREVIEW_MODE:
            validate_preview_cutoff(body.as_of)
            if body.email != sample["question"] and not body.manual:
                raise HTTPException(422, "Load the supplied sample brief to preview extraction.")
            draft = local_draft(sample if body.email == sample["question"] else None, model="Sample data")
            return {"draft": draft, "evidence_case_id": body.evidence_case_id, "as_of": body.as_of,
                    "human_review_required": True, "model": draft["model"]}
        if body.email == sample["question"]:
            draft = local_draft(sample)
        elif body.manual:
            draft = local_draft()
        else:
            draft = extract_email(body.email)
    except HTTPException:
        raise
    except GeminiAPIError as exc:
        status, detail = model_error_detail(exc)
        raise HTTPException(status, detail) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        status, detail = model_error_detail(exc)
        raise HTTPException(status, detail) from exc
    return {"draft": draft, "evidence_case_id": body.evidence_case_id, "as_of": body.as_of,
            "human_review_required": True, "model": draft["model"]}


@app.post("/api/plan")
def plan(body: PlanBody):
    if not body.approve_for_planning:
        raise HTTPException(409, "Confirm the reviewed fields before planning.")
    rows = load_demo_requests()
    evidence_case = next((row for row in rows if row["case_id"] == body.evidence_case_id), None)
    if evidence_case is None:
        raise HTTPException(422, "Choose a valid demo evidence case.")
    try:
        date.fromisoformat(body.as_of)
    except ValueError as exc:
        raise HTTPException(422, "Decision cutoff must use YYYY-MM-DD.") from exc
    errors = validate_reviewed_request(body.fields, body.email)
    if errors:
        raise HTTPException(422, {"message": "Review the request fields.", "errors": errors})
    deadline = date.fromisoformat(str(body.fields["decision_deadline"]))
    cutoff = date.fromisoformat(body.as_of)
    if deadline < cutoff:
        raise HTTPException(422, "Decision deadline cannot be earlier than the evidence cutoff.")
    if PREVIEW_MODE:
        validate_preview_cutoff(body.as_of)
        return preview_plan(body)

    if not api_key_present():
        raise HTTPException(503, "GEMINI_API_KEY is missing from the server process. Set it in the same terminal, then restart the server.")
    model_name = configured_model()
    ledger = ModelUsage(call_limit=7, output_limit=6986)
    extractor, verifier = model_pair(model_name, ledger)
    request = {
        "case_id": evidence_case["case_id"],
        "campaign_id": evidence_case["campaign_id"],
        "question": body.email,
        "as_of": body.as_of,
        "decision_deadline": str(body.fields["decision_deadline"]),
        "budget_usd": str(body.fields["budget_usd"]),
        "objective": str(body.fields["objective"]),
        "success_event": str(body.fields["success_event"]),
        "outcome_value_usd": "" if body.fields.get("outcome_value_usd") is None else str(body.fields["outcome_value_usd"]),
        "incentive_cost_usd": "" if body.fields.get("incentive_cost_usd") is None else str(body.fields["incentive_cost_usd"]),
        "secondary_metric": str(body.fields["secondary_metric"]),
        "secondary_operator": str(body.fields["secondary_operator"]),
        "secondary_limit_pct": str(body.fields["secondary_limit_pct"]),
    }
    run_id = uuid4().hex[:12]
    # Keep temporary request and output files outside both the product source and the benchmark checkout.
    with tempfile.TemporaryDirectory(prefix=f"campaign-planner-{run_id}-") as temp:
        folder = Path(temp)
        input_path, output_path = folder / "request.csv", folder / "output.csv"
        with input_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(request))
            writer.writeheader()
            writer.writerow(request)
        result = run_pipeline(
            input_path, output_path=output_path,
            usage_report_path=folder / "evaluation" / "usage_report.md",
            extractor=extractor, verifier=verifier,
            runtime_limit_seconds=120, max_concurrent_requests=1,
            max_concurrent_specifications=1, enable_media_inspection=True,
            media_cache_path=folder / "media_inspections.json", media_root=DATASET,
            verified_cache_path=folder / "verified_specs.json",
        )
        if not isinstance(result, PipelineResult) or not output_path.is_file():
            raise HTTPException(500, "Planning did not produce a campaign plan.")
        with output_path.open(newline="", encoding="utf-8") as handle:
            row = next(csv.DictReader(handle), None)
        if row is None:
            raise HTTPException(500, "Planning returned no output row.")
        if row.get("rationale", "").startswith("Planning stopped at"):
            if ledger.failure is not None:
                status, detail = model_error_detail(ledger.failure)
                raise HTTPException(status, detail)
            raise HTTPException(503, "Planning stopped before a recommendation was produced. Check the Gemini free-tier quota and server log.")
        plan_json = {name: json.loads(row[name]) for name in OUTPUT_COLUMNS if name.endswith("_json")}
        plan_json.update({"case_id": row["case_id"], "unallocated_budget_usd": row["unallocated_budget_usd"],
                          "rationale": row["rationale"]})
        csv_buffer = StringIO(newline="")
        writer = csv.DictWriter(csv_buffer, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerow(row)
        plan_csv = csv_buffer.getvalue()
        provider_usage = ledger.summary()
        stages = provider_usage["stages"]
        models = [
            {"role": stage, "model": model_name, **counts}
            for stage, counts in stages.items()
        ]
        input_tokens = sum(row["input_tokens"] for row in models)
        output_tokens = sum(row["output_tokens"] for row in models)
        usage = {
            "models": models, "requests": 1, "elapsed_seconds": result.elapsed_seconds,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "average_tokens_per_request": input_tokens + output_tokens,
            "estimated_cost_usd": None, "provider_usage": provider_usage,
        }
    notice = ("Demo evidence context selected from the supplied benchmark data. "
              "Connect the customer's own campaign data before using this for a real account.")
    if ledger.failure is not None and stages.get("media", {}).get("calls"):
        _, detail = model_error_detail(ledger.failure)
        notice += f" Some creative inspections could not complete. {detail}"
    return {"run_id": run_id, "model": model_name, "plan": plan_json, "usage": usage,
            "review_status": result.status, "message": result.message, "output_csv": plan_csv,
            "notice": notice}


def validate_preview_cutoff(as_of: str) -> None:
    if as_of != preview.REQUEST["as_of"]:
        raise HTTPException(422, "The standalone preview uses the cutoff shown when you select its sample.")


def preview_plan(body: PlanBody) -> dict[str, Any]:
    fields = local_draft(preview.REQUEST, model="Sample data")
    numbers = {"budget_usd", "secondary_limit_pct"}
    optionals = {"outcome_value_usd", "incentive_cost_usd"}
    extras = {"decision_deadline", "objective", "success_event", "secondary_metric", "secondary_operator"}
    matches = (
        body.email == preview.REQUEST["question"]
        and all(float(body.fields[name]) == float(fields[name]) for name in numbers)
        and all(body.fields.get(name) is None for name in optionals)
        and all(body.fields[name] == fields[name] for name in extras)
    )
    if not matches:
        raise HTTPException(422, "The standalone preview has a fixed example. Reload the sample to build its plan.")
    row = {key: json.dumps(value, ensure_ascii=False) if key.endswith("_json") else value
           for key, value in preview.PLAN.items()}
    csv_buffer = StringIO(newline="")
    writer = csv.DictWriter(csv_buffer, fieldnames=list(row), lineterminator="\n")
    writer.writeheader()
    writer.writerow(row)
    return {
        "run_id": "preview-01", "model": "Sample data", "plan": preview.PLAN,
        "usage": {"models": [], "requests": 1, "input_tokens": 0, "output_tokens": 0,
                  "total_tokens": 0, "provider_usage": {"call_limit": 0, "output_token_limit": 0, "stages": {}}},
        "review_status": "COMPLETED", "message": "", "output_csv": csv_buffer.getvalue(),
        "notice": "Scripted example for the frontend preview.", "mode": "preview",
    }
