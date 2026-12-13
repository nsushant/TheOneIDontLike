"""Offline contract checks for the Gemini-only demo adapter."""
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from product.gemini import GeminiMediaClient, configured_model, generate_json


class GeminiAdapterTests(unittest.TestCase):
    def setUp(self):
        self.payloads = []

    def fake_open(self, request, timeout):
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")
        self.assertLessEqual(timeout, 35)
        self.payloads.append(json.loads(request.data))
        return io.BytesIO(json.dumps({
            "candidates": [{"content": {"parts": [{"text": '{"ok":true}'}]}}],
            "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4},
        }).encode())

    @patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
    def test_text_request_uses_structured_json_and_one_candidate(self):
        with patch("product.gemini.urlopen", self.fake_open):
            parsed, usage = generate_json(system_prompt="rules", user_prompt="brief",
                                          schema={"type": "object", "properties": {"ok": {"type": "boolean"}}})
        self.assertEqual(parsed, {"ok": True})
        self.assertEqual(usage, {"input_tokens": 12, "output_tokens": 4})
        body = self.payloads[0]
        self.assertEqual(body["generationConfig"]["candidateCount"], 1)
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertNotIn("thinkingBudget", body["generationConfig"])
        self.assertEqual(body["contents"][0]["parts"], [{"text": "brief"}])

    @patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
    def test_media_inspection_sends_image_to_gemini(self):
        client = GeminiMediaClient(configured_model())
        with patch("product.gemini.urlopen", self.fake_open):
            response = client.with_options(timeout=10).responses.create(
                model=configured_model(), max_output_tokens=350,
                input=[{"role": "user", "content": [
                    {"type": "input_text", "text": "Describe the frame"},
                    {"type": "input_image", "image_url": "data:image/png;base64,YQ=="},
                ]}],
                text={"format": {"schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}}}},
            )
        self.assertEqual(json.loads(response.output_text), {"ok": True})
        self.assertEqual(response.usage.input_tokens, 12)
        self.assertEqual(self.payloads[0]["contents"][0]["parts"][1],
                         {"inlineData": {"mimeType": "image/png", "data": "YQ=="}})

    @patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
    def test_existing_media_inspector_uses_gemini_client(self):
        # Importing app loads the sibling campaign engine under campaign_engine.
        import product.app  # noqa: F401
        from campaign_engine.media_inspection import MediaInspector

        def image_response(request, timeout):
            self.payloads.append(json.loads(request.data))
            return io.BytesIO(json.dumps({
                "candidates": [{"content": {"parts": [{"text": json.dumps({
                    "observations": [{"timestamp_seconds": None, "visible_detail": "A green poster"}]
                })}]}}],
                "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 10},
            }).encode())

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "creative.png").write_bytes(b"fake-image")
            inspector = MediaInspector(GeminiMediaClient(configured_model()), configured_model(),
                                       root / "cache.json", root)
            with patch("product.gemini.urlopen", image_response):
                observations = inspector.inspect("creative.png", deadline=time.monotonic() + 15)
        self.assertEqual(observations[0]["visible_detail"], "A green poster")
        self.assertEqual(inspector.usage["calls"], 1)
        self.assertIn("inlineData", self.payloads[0]["contents"][0]["parts"][2])

    @patch.dict(os.environ, {"GEMINI_MODEL": "gpt-6-luna"})
    def test_non_gemini_model_is_rejected_before_any_call(self):
        with self.assertRaises(ValueError):
            configured_model()

    @patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.1-flash-lite"})
    def test_second_free_tier_model_is_manual_option(self):
        self.assertEqual(configured_model(), "gemini-3.1-flash-lite")

    @patch.dict(os.environ, {"GEMINI_API_KEY": "budget-test-key"})
    def test_budget_stops_changed_prompt_before_network_call(self):
        from product.gemini import GeminiAPIError
        from product.model_usage import ModelUsage

        ledger = ModelUsage(call_limit=1, output_limit=2200)
        arguments = {"system_prompt": "rules", "schema": {"type": "object"}, "ledger": ledger}
        with patch("product.gemini.urlopen", return_value=self.fake_open_for_budget()) as provider:
            generate_json(user_prompt="first", **arguments)
            generate_json(user_prompt="first", **arguments)
            with self.assertRaisesRegex(GeminiAPIError, "budget_exhausted"):
                generate_json(user_prompt="changed", **arguments)
        provider.assert_called_once()

    @staticmethod
    def fake_open_for_budget():
        return io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"{}"}]}}]}')


class DemoRouteTests(unittest.TestCase):
    def test_extract_route_uses_gemini_and_explains_quota(self):
        from fastapi.testclient import TestClient
        from product.app import app
        client = TestClient(app)
        case = client.get("/api/demo-cases").json()["cases"][0]
        body = {"email": case["question"] + " Please review this request.",
                "evidence_case_id": case["case_id"], "as_of": case["as_of"]}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch("product.app.extract_email", return_value={"model": configured_model()}):
                success = client.post("/api/extract", json=body)
            from product.gemini import GeminiAPIError
            with patch("product.app.extract_email", side_effect=GeminiAPIError(429, "api_error")):
                limited = client.post("/api/extract", json=body)
        self.assertEqual(success.status_code, 200)
        self.assertEqual(success.json()["model"], "gemini-3.5-flash-lite")
        self.assertEqual(limited.status_code, 503)
        self.assertIn("free-tier", limited.json()["detail"])

    def test_all_sample_drafts_and_manual_entry_work_without_provider(self):
        from fastapi.testclient import TestClient
        from product.app import app
        client = TestClient(app)
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("product.gemini.urlopen") as provider:
            for case in client.get("/api/demo-cases").json()["cases"]:
                body = {"email": case["question"], "evidence_case_id": case["case_id"], "as_of": case["as_of"]}
                result = client.post("/api/extract", json=body)
                self.assertEqual(result.status_code, 200, result.text)
                draft = result.json()["draft"]
                self.assertEqual(draft["source"], "sample_fields")
                self.assertEqual(draft["budget_usd"], case["budget_usd"])
                self.assertEqual(draft["missing_fields"], [])
                self.assertEqual(draft["usage"]["input_tokens"], 0)
            body.update(email="Please review this new campaign brief.", manual=True)
            draft = client.post("/api/extract", json=body).json()["draft"]
            self.assertEqual(draft["source"], "manual")
            self.assertIsNone(draft["budget_usd"])
            provider.assert_not_called()

    def test_repeated_plan_replays_model_responses_through_real_pipeline(self):
        from fastapi.testclient import TestClient
        from product.app import app
        from product.intake import REQUIRED_FIELDS
        from uuid import uuid4

        calls = []

        def fake_provider(request, timeout):
            envelope = json.loads(request.data)
            schema = envelope["generationConfig"]["responseJsonSchema"]
            if "verdict" in schema["properties"]:
                prompt = json.loads(envelope["contents"][0]["parts"][0]["text"])
                self.assertNotIn("structured_request", prompt["proposed_spec"])
                self.assertTrue(prompt["campaign_brief_relevant_sections"])
                data = {"verdict": "PASS", "issues": []}
                calls.append("verifier")
            elif "observations" in schema["properties"]:
                data = {"observations": []}
                calls.append("media")
            else:
                data = {field: [] for field in schema["required"]}
                data["outcome_refinement"] = None
                calls.append("extractor")
            return io.BytesIO(json.dumps({
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(data)}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20},
            }).encode())

        client = TestClient(app)
        case = client.get("/api/demo-cases").json()["cases"][0]
        body = {"email": case["question"], "evidence_case_id": case["case_id"], "as_of": case["as_of"]}
        draft = client.post("/api/extract", json=body).json()["draft"]
        fields = {name: draft[name] for name in (*REQUIRED_FIELDS, "outcome_value_usd", "incentive_cost_usd")}
        body.update(fields=fields, approve_for_planning=True)
        with patch.dict(os.environ, {"GEMINI_API_KEY": uuid4().hex}), patch("product.gemini.urlopen", fake_provider):
            first = client.post("/api/plan", json=body)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(calls[:2], ["extractor", "verifier"])
            cold_calls = len(calls)
            second = client.post("/api/plan", json=body)
            self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(len(calls), cold_calls)
        self.assertEqual(first.json()["plan"], second.json()["plan"])
        replay = second.json()["usage"]["provider_usage"]["stages"]
        self.assertEqual(sum(row["calls"] for row in replay.values()), 0)
        self.assertEqual(sum(row["cache_hits"] for row in replay.values()), cold_calls)
        self.assertEqual(second.json()["usage"]["total_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
