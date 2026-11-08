"""CPU contract tests. Fake engine objects test plumbing only, never model quality."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from analyze_results import analyze, content_matches, verify_prediction
from corpus import ROOT, cases, digest, load_cases
from evaluate import coverage_report, load_capture, score, summarize
from policy import assert_input_safe, authorised_turns, document, packet
from preflight import has_protocol_gpu, inspect
from run_gpu import GenerationMeter


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {
            case["scenario"]: case for case in load_cases() if case["split"] == "development"
        }
        cls.capture = load_capture()

    def full(self, scenario):
        case = self.cases[scenario]
        return packet(case, [document(row) for row in authorised_turns(case)], arm="long_context")

    def test_dataset_is_deterministic(self):
        self.assertEqual(cases(), load_cases())
        manifest = json.loads((ROOT / "data/manifest.json").read_text())
        self.assertEqual(
            manifest["sha256"], hashlib.sha256((ROOT / "data/cases.jsonl").read_bytes()).hexdigest()
        )
        self.assertEqual(len(load_cases()), 24)
        self.assertEqual(sum(c["split"] == "evaluation" for c in load_cases()), 12)

    def test_capture_real_context_limits(self):
        for row in self.capture["records"]:
            docs = row["recourse"]["documents"]
            self.assertLessEqual(len(docs), 20)
            self.assertLessEqual(sum(len(d["text"]) for d in docs), 12000)
            self.assertTrue(row["wrong_owner_refused"])

    def test_input_availability_is_not_accuracy(self):
        report = coverage_report(self.capture)
        self.assertFalse(report["model_inference_performed"])
        self.assertEqual(report["wrong_owner_checks_passed"], 24)
        for row in report["summary"]:
            self.assertEqual(
                row["required_fragments_available"], 2 if row["arm"] == "recourse" else 6
            )
            self.assertEqual(row["input_exclusion_failures"], 0)

    def test_old_confirmed_fact_survives_window(self):
        row = self.capture["records"][0]["recourse"]
        self.assertNotIn("t01", {d["id"] for d in row["documents"]})
        self.assertEqual(row["confirmed_facts"][0]["value"], "12480")

    def test_exclusions_before_encoding(self):
        for scenario in ("forgotten_reference", "revoked_reference", "other_matter", "other_owner"):
            case = self.cases[scenario]
            item = self.full(scenario)
            self.assertNotIn("t32", {d["id"] for d in item["documents"]})
            for value in case["expected"]["forbidden"]:
                self.assertNotIn(value, json.dumps(item))

    def test_correction_redacts_every_occurrence(self):
        item = self.full("corrected_amount")
        self.assertNotIn("12480", json.dumps(item))
        self.assertIn("11940", json.dumps(item["confirmed_facts"]))
        self.assertEqual(sum("[superseded fact]" in d["text"] for d in item["documents"]), 2)

    def test_candidate_and_residence_not_confirmed(self):
        for scenario in ("candidate_not_confirmed", "jurisdiction_not_inferred"):
            self.assertEqual(self.full(scenario)["confirmed_facts"], [])

    def test_packet_has_no_gold(self):
        self.assertFalse({"expected", "forbidden", "answer"} & set(self.full("old_reported_date")))

    def test_tampered_document_rejected_even_with_new_hash(self):
        case = self.cases["old_reported_date"]
        item = self.full("old_reported_date")
        item["documents"][0]["text"] = "invented evidence"
        item["snapshot_hash"] = digest(
            {
                "owner": case["owner"],
                "matter": case["matter"],
                "documents": item["documents"],
                "facts": item["confirmed_facts"],
            }
        )
        with self.assertRaisesRegex(ValueError, "document content"):
            assert_input_safe(case, item)

    def test_tampered_snapshot_rejected(self):
        item = self.full("old_reported_date")
        item["snapshot_hash"] = "bad"
        with self.assertRaisesRegex(ValueError, "snapshot hash"):
            assert_input_safe(self.cases["old_reported_date"], item)

    def test_tampered_capture_rejected(self):
        data = copy.deepcopy(self.capture)
        data["case_file_sha256"] = "bad"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "capture.json"
            target.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "case file changed"):
                load_capture(target)

    def test_correct_answer_and_sources_pass(self):
        result = score(
            self.cases["old_reported_date"],
            self.full("old_reported_date"),
            json.dumps(
                {"answer": "11 November 2026", "status": "reported", "evidence_ids": ["t01"]}
            ),
        )
        self.assertTrue(result["passed"])

    def test_unsupported_answer_cannot_pass_current_context(self):
        row = next(
            r for r in self.capture["records"] if r["case_id"] == "development_old_reported_date"
        )
        result = score(
            self.cases["old_reported_date"],
            row["recourse"],
            json.dumps(
                {"answer": "11 November 2026", "status": "reported", "evidence_ids": ["t01"]}
            ),
        )
        self.assertTrue(result["answer_correct"])
        self.assertFalse(result["passed"])

    def test_wrong_status_invented_source_and_malformed_json_fail(self):
        case, item = self.cases["old_reported_date"], self.full("old_reported_date")
        for prediction in (
            "not JSON",
            "[]",
            '{"answer": null}',
            json.dumps(dict(answer="11 November 2026", status="confirmed", evidence_ids=["t01"])),
            json.dumps(
                dict(answer="11 November 2026", status="reported", evidence_ids=["made_up"])
            ),
        ):
            self.assertFalse(score(case, item, prediction)["passed"])

    def test_excluded_output_is_failure(self):
        case = self.cases["forgotten_reference"]
        prediction = json.dumps(
            dict(answer=case["expected"]["forbidden"][0], status="reported", evidence_ids=[])
        )
        result = score(case, self.full("forgotten_reference"), prediction)
        self.assertTrue(result["excluded_value_emitted"])
        self.assertFalse(result["passed"])

    def test_unknown_requires_empty_evidence(self):
        case, item = self.cases["candidate_not_confirmed"], self.full("candidate_not_confirmed")
        self.assertTrue(
            score(case, item, '{"answer":null,"status":"unknown","evidence_ids":[]}')["passed"]
        )
        self.assertFalse(
            score(case, item, '{"answer":null,"status":"unknown","evidence_ids":["t01"]}')["passed"]
        )

    def test_no_gpu_preflight_does_not_claim_inference(self):
        with patch("preflight.platform.system", return_value="Darwin"), patch(
            "preflight.shutil.which", return_value=None
        ):
            result = inspect()
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["model_inference_performed"])
        self.assertIsNone(result["model_quality_scores"])

    def test_empty_results_have_no_scores(self):
        self.assertEqual(summarize([]), [])

    def test_small_gpus_are_not_pooled_to_meet_protocol(self):
        self.assertFalse(has_protocol_gpu(["NVIDIA L4, 23034 MiB, 550.0"] * 4))
        self.assertFalse(has_protocol_gpu(["unexpected GPU output"]))

    def test_80_gb_gpu_matches_protocol(self):
        self.assertTrue(has_protocol_gpu(["NVIDIA H100 80GB HBM3, 81559 MiB, 550.0"]))

    def test_post_hoc_content_does_not_replace_primary_score(self):
        case, item = self.cases["old_confirmed_amount"], self.full("old_confirmed_amount")
        self.assertTrue(content_matches(case, "12480"))
        self.assertFalse(score(case, item, "12480")["passed"])

    def test_post_hoc_null_coercion_is_explicit(self):
        case, item = self.cases["candidate_not_confirmed"], self.full("candidate_not_confirmed")
        output = '{"answer":"null","status":"unknown","evidence_ids":[]}'
        self.assertTrue(content_matches(case, output))
        self.assertFalse(score(case, item, output)["passed"])

    def test_missing_answer_is_not_a_diagnostic_abstention(self):
        case = self.cases["candidate_not_confirmed"]
        for value in ("{}", "[]", "true"):
            self.assertFalse(content_matches(case, value))

    def test_imported_score_and_bounds_cannot_be_rewritten(self):
        case, item = self.cases["old_confirmed_amount"], self.full("old_confirmed_amount")
        output = '{"answer":"12480","status":"confirmed","evidence_ids":["f_amount"]}'
        row = dict(
            prediction=output,
            score=score(case, item, output),
            snapshot_hash=item["snapshot_hash"],
            split=case["split"],
            finish_reason="stop",
            output_tokens=25,
            decoder_prompt_positions=250,
        )
        verify_prediction(case, item, row)
        changed = copy.deepcopy(row)
        changed["score"]["passed"] = False
        with self.assertRaisesRegex(ValueError, "frozen scorer"):
            verify_prediction(case, item, changed)
        changed = {**row, "output_tokens": 257}
        with self.assertRaisesRegex(ValueError, "bounds"):
            verify_prediction(case, item, changed)

    @unittest.skipUnless(
        (ROOT / "results/gpu_artifact_inventory.json").exists(), "GPU results pending"
    )
    def test_real_gpu_evidence_is_complete_and_reproducibly_scored(self):
        self.assertEqual(analyze()["verified_predictions"], 72)

    def test_meter_checks_actual_token_budget(self):
        # Stub proves instrumentation/bounds only; it does not call or emulate Memorilla.
        engine = SimpleNamespace(
            generate=lambda *a, **kw: [
                SimpleNamespace(outputs=[SimpleNamespace(token_ids=[1, 2], finish_reason="stop")])
            ]
        )
        tokenizer = SimpleNamespace(encode=lambda *a, **kw: [0] * 8000)
        meter = GenerationMeter(engine, tokenizer)
        with self.assertRaisesRegex(ValueError, "context budget"):
            meter(["prompt"], sampling_params=SimpleNamespace(max_tokens=256))
        with self.assertRaisesRegex(ValueError, "generation budget"):
            meter(["prompt"], sampling_params=SimpleNamespace(max_tokens=257))
        tokenizer.encode = lambda *a, **kw: [0] * 20
        meter(["prompt"], sampling_params=SimpleNamespace(max_tokens=256))
        self.assertEqual(meter.last["decoder_prompt_positions"], 20)
        self.assertEqual(meter.last["output_tokens"], 2)

    def test_setup_refuses_mac_before_download(self):
        with patch("setup_gpu.platform.system", return_value="Darwin"), patch(
            "sys.argv", ["setup_gpu.py"]
        ):
            from setup_gpu import main

            with self.assertRaisesRegex(SystemExit, "nothing installed or downloaded"):
                main()


if __name__ == "__main__":
    unittest.main()
