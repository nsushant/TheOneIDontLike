"""Exercise the collaborator workflow with a copy of the product alone."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class PreviewRouteTests(unittest.TestCase):
    def test_standalone_preview_workflow(self):
        product = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(product, Path(folder) / "product",
                            ignore=shutil.ignore_patterns("__pycache__", "tests"))
            env = dict(os.environ)
            for key in ("FIELDNOTE_MODE", "CAMPAIGN_ENGINE_ROOT", "PYTHONPATH"):
                env.pop(key, None)
            env["GEMINI_API_KEY"] = "unused-test-placeholder"
            result = subprocess.run(
                [sys.executable, "-c", """
import csv
import json
from unittest.mock import patch
from fastapi.testclient import TestClient
from product.app import app

with TestClient(app) as client, patch("product.gemini.urlopen") as provider:
    assert client.get("/").status_code == 200
    assert client.get("/openapi.json").status_code == 200
    health = client.get("/api/health").json()
    assert health["mode"] == "preview"
    assert health["provider"] == "fixture"
    assert not health["engine_data_available"]
    case = client.get("/api/demo-cases").json()["cases"][0]
    params = {"case_id": case["case_id"], "as_of": case["as_of"]}
    context = client.get("/api/demo-context", params=params)
    assert context.status_code == 200, context.text
    assert context.json()["evidence"]["pending"]["outcomes"]
    assert client.get("/api/demo-context", params={**params, "as_of": "2026-03-11"}).status_code == 422
    body = {"email": case["question"], "evidence_case_id": case["case_id"], "as_of": case["as_of"]}
    intake = client.post("/api/extract", json=body)
    assert intake.status_code == 200, intake.text
    fields = {key: intake.json()["draft"][key] for key in (
        "decision_deadline", "budget_usd", "objective", "success_event", "secondary_metric",
        "secondary_operator", "secondary_limit_pct", "outcome_value_usd", "incentive_cost_usd"
    )}
    body["fields"] = fields
    assert client.post("/api/plan", json=body).status_code == 409
    body["approve_for_planning"] = True
    result = client.post("/api/plan", json=body)
    assert result.status_code == 200, result.text
    payload = result.json()
    plan = payload["plan"]
    assert payload["usage"]["total_tokens"] == 0
    assert plan["creative_recommendations_json"]
    assert plan["comparisons_json"]
    row = next(csv.DictReader(payload["output_csv"].splitlines()))
    assert json.loads(row["allocations_json"]) == plan["allocations_json"]
    assert float(row["unallocated_budget_usd"]) + sum(
        allocation["allocation_usd"] for allocation in plan["allocations_json"]
    ) == float(fields["budget_usd"])
    body["fields"]["budget_usd"] = 1450
    assert client.post("/api/plan", json=body).status_code == 422
    provider.assert_not_called()
"""],
                cwd=folder, env=env, text=True, capture_output=True, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
