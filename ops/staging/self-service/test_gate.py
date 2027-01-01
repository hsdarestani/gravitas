import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("gate.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
A, B, W = "a"*40, "b"*40, "c"*40
R = "123"
D = "d"*40
E = "e"*40
F = "f"*40
P = {p: W for p in gate.PROTECTED}


def evidence():
    return {
        f"git/commits/{B}": {"tree": {"sha": A}},
        f"git/trees/{A}": {"truncated": False, "tree": [{"path": ".github", "sha": W}, {"path": "ops", "sha": W}, {"path": "backend", "sha": D, "type": "tree"}, {"path": "scripts", "sha": E, "type": "tree"}]},
        f"git/trees/{D}": {"truncated": False, "tree": [{"path": "requirements.txt", "sha": W}, {"path": "gravitas_backend", "sha": F, "type": "tree"}]},
        f"git/trees/{E}": {"truncated": False, "tree": [{"path": "test-prelaunch-public-browser.cjs", "sha": W}]},
        f"git/trees/{F}": {"truncated": False, "tree": [{"path": "workspace_staging_settings.py", "sha": W}]},
        "git/ref/heads/release%2Fconsolidated-staging": {"object": {"sha": B}},
        "rules/branches/release%2Fconsolidated-staging": [
            {"type": "deletion"}, {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": True,
                "require_code_owner_review": False, "require_last_push_approval": False}},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "validate"}, {"context": "public-browser (chromium)"}]}}],
        f"compare/{A}...{B}": {"status": "ahead", "merge_base_commit": {"sha": A}},
        f"actions/runs/{R}": {"head_sha": B, "head_branch": gate.BRANCH, "event": "push",
            "status": "in_progress", "actor": {"login": "kiaa-raad"}, "triggering_actor": {"login": "kiaa-raad"}, "path": gate.WORKFLOW, "repository": {"full_name": gate.REPO},
            "head_repository": {"full_name": gate.REPO}},
        f"contents/{gate.WORKFLOW}?ref={B}": {"sha": W},
        f"actions/runs/{R}/jobs?per_page=100": {"total_count": 2, "jobs": [
            {"head_sha": B, "name": "integration-checks", "status": "completed", "conclusion": "success"},
            {"head_sha": B, "name": "trusted-release-checks", "status": "completed", "conclusion": "success"}]},
        "actions/workflows/deploy.yml/runs?branch=main&per_page=100": {"workflow_runs": [{"status": "completed"}]},
    }


class GateTests(unittest.TestCase):
    def allow(self, data):
        gate.verify(B, A, R, W, P, get=data.__getitem__)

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

    def test_reject_missing_pr_rule(self):
        data = evidence()
        data["rules/branches/release%2Fconsolidated-staging"].pop(2)
        with self.assertRaisesRegex(ValueError, "protected merge"): self.allow(data)

    def test_reject_protected_tree_change(self):
        data = evidence()
        data[f"git/trees/{A}"]["tree"][0]["sha"] = D
        with self.assertRaisesRegex(ValueError, "protected infrastructure"): self.allow(data)

    def test_reject_new_infrastructure_path(self):
        data = evidence()
        data[f"git/trees/{A}"]["tree"][1]["sha"] = E
        with self.assertRaisesRegex(ValueError, "protected infrastructure"): self.allow(data)

    def test_allow_contributor_browser_driver_change(self):
        data = evidence()
        data[f"git/trees/{E}"]["tree"][0]["sha"] = D
        self.allow(data)

    def test_reject_missing_trusted_checks(self):
        data = evidence()
        data[f"actions/runs/{R}/jobs?per_page=100"]["jobs"].pop()
        data[f"actions/runs/{R}/jobs?per_page=100"]["total_count"] = 1
        with self.assertRaisesRegex(ValueError, "trusted-release-checks"): self.allow(data)

    def test_reject_failed_trusted_checks(self):
        data = evidence()
        data[f"actions/runs/{R}/jobs?per_page=100"]["jobs"][1]["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "trusted-release-checks"): self.allow(data)

    def test_reject_unknown_actor(self):
        data = evidence()
        data[f"actions/runs/{R}"]["actor"]["login"] = "unknown"
        with self.assertRaisesRegex(ValueError, "unauthorized integration actor"): self.allow(data)

    def test_reject_unknown_rerun_actor(self):
        data = evidence()
        data[f"actions/runs/{R}"]["triggering_actor"]["login"] = "unknown"
        with self.assertRaisesRegex(ValueError, "unauthorized integration actor"): self.allow(data)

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
