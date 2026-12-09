import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CliTests(unittest.TestCase):
    def fixture(self):
        return json.loads((ROOT / "plan.json").read_text(encoding="utf-8"))

    def cli(self, data, expected):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run([sys.executable, "impact.py", str(path)], cwd=ROOT,
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual(expected, result.returncode, result.stderr)
        return json.loads(result.stdout) if expected != 2 else result.stderr

    def test_bridge_plan_passes_all_stages_and_is_deterministic(self):
        plan = self.fixture()
        report = self.cli(plan, 0)
        self.assertEqual(report["decision"], "eligible")
        self.assertEqual([s["stage"] for s in report["stages"]],
                         ["support-overlap", "upgrade-core", "complete-adoption"])
        plan["catalog"] = dict(reversed(list(plan["catalog"].items())))
        self.assertEqual(report, self.cli(plan, 0))

    def test_direct_core_upgrade_has_transitive_breakage_even_if_approved(self):
        plan = self.fixture()
        plan["stages"].pop(0)
        report = self.cli(plan, 1)
        red = report["stages"][0]["impact"][0]
        self.assertEqual(red["approval"], "met")
        self.assertEqual(report["deferred_stages"], ["complete-adoption"])
        self.assertEqual(red["incompatibilities"], [{
            "consumer": "widget-sdk", "dependency": "http-core", "selected": "2.0.0",
            "constraint": ">=1.0.0,<2.0.0",
            "path": ["service:checkout", "shop-components", "widget-sdk", "http-core"]
        }])

    def test_red_approval_does_not_count_requester(self):
        plan = self.fixture()
        plan["stages"][0]["requester"] = "reviewer-sec"
        report = self.cli(plan, 1)
        red = report["stages"][0]["impact"][0]
        self.assertEqual(red["qualifying_reviewers"], ["reviewer-reliability"])
        self.assertEqual(red["approval"], "blocked")
        self.assertFalse(red["incompatibilities"])

    def test_cycle_in_active_stage_is_invalid(self):
        plan = self.fixture()
        plan["catalog"]["http-core"]["2.0.0"]["shop-components"] = ">=1.0.0"
        message = self.cli(plan, 2)
        self.assertIn("dependency cycle: http-core -> shop-components -> widget-sdk -> http-core", message)

    def test_catalog_rejects_unknown_even_in_inactive_version(self):
        plan = self.fixture()
        plan["catalog"]["http-core"]["3.0.0"] = {"ghost": ">=1.0.0"}
        self.assertIn("unknown reference ghost", self.cli(plan, 2))

    def test_test_waves_follow_candidate_dependency_order(self):
        plan = self.fixture()
        plan["stages"] = [{
            "id": "atomic-major", "requester": "release-owner",
            "set_versions": {"http-core": "2.0.0", "widget-sdk": "2.0.0"},
            "approvals": {"checkout": ["reviewer-sec", "reviewer-reliability"]}
        }]
        out = self.cli(plan, 0)["stages"][0]
        self.assertEqual(out["test_waves"], [{"order": 1, "validate_packages": ["http-core"]},
                         {"order": 2, "validate_packages": ["widget-sdk"]},
                         {"order": 3, "retest_services": ["checkout"]}])

    def test_new_edge_and_shortest_deterministic_witness(self):
        plan = self.fixture()
        plan["services"]["checkout"]["requires"]["widget-sdk"] = ">=1.0.0"
        plan["stages"] = plan["stages"][:2]
        upgraded_core = self.cli(plan, 0)["stages"][1]["impact"][0]["upgrade_witnesses"][0]
        self.assertEqual(upgraded_core["path"], ["service:checkout", "widget-sdk", "http-core"])

    def test_invalid_range_does_not_short_circuit(self):
        plan = self.fixture()
        plan["catalog"]["widget-sdk"]["2.0.0"]["http-core"] += ",^2.0.0"
        self.assertIn("invalid compatibility clause", self.cli(plan, 2))

    def test_demo_distinguishes_approval_and_compatibility(self):
        output = subprocess.check_output([sys.executable, "demo.py"], cwd=ROOT, text=True, timeout=10)
        reports = json.loads(output)
        self.assertEqual({k: v["decision"] for k, v in reports.items()}, {
            "approved-bridge": "eligible", "core-first": "block", "missing-red-review": "block"
        })


if __name__ == "__main__":
    unittest.main()
