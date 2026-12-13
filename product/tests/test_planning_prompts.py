import json
import unittest

from product.planning_prompts import compact_planning_prompt


class PlanningPromptTests(unittest.TestCase):
    def test_verifier_receives_full_sources_and_material_draft_fields(self):
        question = "Exclude Boston. Commit at least $50 to the approved video."
        brief = "Launch before the spring drop expires. Test allowance is $25."
        constraint = {"kind": "exclude", "target_type": "region", "target_value": "Boston",
                      "source": "question", "quote": "Exclude Boston."}
        payload = {
            "question": question, "campaign_brief_relevant_sections": [brief],
            "request_fields": {"as_of": "2026-03-10", "budget_usd": 0, "decision_deadline": "2026-03-12",
                               "outcome_value_usd": None},
            "proposed_spec": {"structured_request": {"budget_usd": 0}, "instructions": [],
                              "allocation_constraints": [constraint],
                              "caveats": [{"issue": "Undated timing condition"}]},
            "repair_feedback": [{"message": "Check minimum spend requirements."}],
        }
        compact = json.loads(compact_planning_prompt(json.dumps(payload), verification=True))
        self.assertEqual(compact["question"], question)
        self.assertEqual(compact["campaign_brief_relevant_sections"], [brief])
        self.assertEqual(compact["request_fields"], {"budget_usd": 0, "decision_deadline": "2026-03-12"})
        self.assertEqual(compact["proposed_spec"]["allocation_constraints"], [constraint])
        self.assertEqual(compact["proposed_spec"]["caveats"], payload["proposed_spec"]["caveats"])
        self.assertEqual(compact["repair_feedback"], payload["repair_feedback"])
