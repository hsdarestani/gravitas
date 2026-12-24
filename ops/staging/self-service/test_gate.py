import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("gate.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
A, B, W = "a"*40, "b"*40, "c"*40
R = "123"


def evidence():
    return {
        "git/ref/heads/release%2Fconsolidated-staging": {"object": {"sha": B}},
        "rules/branches/release%2Fconsolidated-staging": [
            {"type": "deletion"}, {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True,
                "require_code_owner_review": True, "require_last_push_approval": True}},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "validate"}, {"context": "public-browser (chromium)"}]}}],
        f"compare/{A}...{B}": {"status": "ahead", "merge_base_commit": {"sha": A}},
        f"actions/runs/{R}": {"head_sha": B, "head_branch": gate.BRANCH, "event": "push",
            "status": "in_progress", "path": gate.WORKFLOW, "repository": {"full_name": gate.REPO},
            "head_repository": {"full_name": gate.REPO}},
        f"contents/{gate.WORKFLOW}?ref={B}": {"sha": W},
        f"actions/runs/{R}/jobs?per_page=100": {"total_count": 1, "jobs": [
            {"head_sha": B, "name": "integration-checks", "status": "completed", "conclusion": "success"}]},
        "actions/workflows/deploy.yml/runs?branch=main&per_page=100": {"workflow_runs": [{"status": "completed"}]},
    }


class GateTests(unittest.TestCase):
    def allow(self, data):
        gate.verify(B, A, R, W, get=data.__getitem__)

    def test_exact_reviewed_release(self):
        self.allow(evidence())

    def test_reject_stale_tip(self):
        data = evidence()
        data["git/ref/heads/release%2Fconsolidated-staging"]["object"]["sha"] = A
        with self.assertRaisesRegex(ValueError, "current integration tip"): self.allow(data)

    def test_reject_history_loss(self):
        data = evidence()
        data[f"compare/{A}...{B}"]["status"] = "diverged"
        with self.assertRaisesRegex(ValueError, "overwrite"): self.allow(data)

    def test_reject_missing_review(self):
        data = evidence()
        data["rules/branches/release%2Fconsolidated-staging"][2]["parameters"]["required_approving_review_count"] = 0
        with self.assertRaisesRegex(ValueError, "independent"): self.allow(data)

    def test_reject_failed_checks(self):
        data = evidence()
        data[f"actions/runs/{R}/jobs?per_page=100"]["jobs"][0]["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "checks did not pass"): self.allow(data)

    def test_reject_unreviewed_workflow(self):
        data = evidence()
        data[f"contents/{gate.WORKFLOW}?ref={B}"]["sha"] = A
        with self.assertRaisesRegex(ValueError, "root-reviewed"): self.allow(data)

    def test_reject_active_production(self):
        data = evidence()
        data["actions/workflows/deploy.yml/runs?branch=main&per_page=100"]["workflow_runs"][0]["status"] = "waiting"
        with self.assertRaisesRegex(ValueError, "production release"): self.allow(data)

    def test_reject_foreign_branch(self):
        data = evidence()
        data[f"actions/runs/{R}"]["head_branch"] = "arbitrary"
        with self.assertRaisesRegex(ValueError, "untrusted integration run"): self.allow(data)


if __name__ == "__main__":
    unittest.main()
