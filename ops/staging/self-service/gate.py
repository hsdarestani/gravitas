"""Fail-closed, server-side authorization for isolated staging integration."""
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO = "hsdarestani/gravitas"
BRANCH = "release/consolidated-staging"
WORKFLOW = ".github/workflows/staging-self-service.yml"
API = "https://api.github.com/repos/" + REPO + "/"
SHA = re.compile(r"[0-9a-f]{40}\Z")
RUN = re.compile(r"[1-9][0-9]{0,19}\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def api(path):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "graviquest-staging-integration"})
    with urllib.request.urlopen(req, timeout=15) as result:
        require(urllib.parse.urlsplit(result.geturl()).hostname == "api.github.com", "unexpected API redirect")
        return json.load(result)


def verify(revision, expected, run_id, workflow_blob, get=api):
    require(all(SHA.fullmatch(x) for x in (revision, expected, workflow_blob)) and RUN.fullmatch(run_id), "invalid immutable evidence")
    require(revision != expected, "candidate already active")
    quoted = urllib.parse.quote(BRANCH, safe="")
    ref = get("git/ref/heads/" + quoted)
    require(ref.get("object", {}).get("sha") == revision, "candidate is not current integration tip")
    branch_rules = get("rules/branches/" + quoted)
    rules = {r["type"]: r.get("parameters", {}) for r in branch_rules}
    require({"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= rules.keys(), "integration branch lacks protected merge/check rules")
    pr = rules["pull_request"]
    require(pr.get("required_approving_review_count", 0) >= 1 and pr.get("dismiss_stale_reviews_on_push") is True
            and pr.get("require_code_owner_review") is True and pr.get("require_last_push_approval") is True,
            "integration branch requires independent and code-owner review")
    required = {c.get("context") for c in rules["required_status_checks"].get("required_status_checks", [])}
    require("validate" in required and "public-browser (chromium)" in required and
            rules["required_status_checks"].get("strict_required_status_checks_policy") is True,
            "integration requires current Platform CI and public browser status checks")
    compare = get(f"compare/{expected}...{revision}")
    require(compare.get("status") == "ahead" and compare.get("merge_base_commit", {}).get("sha") == expected,
            "candidate would overwrite or roll back the active staging release")
    run = get("actions/runs/" + run_id)
    require(run.get("head_sha") == revision and run.get("head_branch") == BRANCH and
            run.get("event") == "push" and run.get("status") == "in_progress" and
            run.get("path", "").split("@")[0] == WORKFLOW and
            run.get("repository", {}).get("full_name") == REPO and
            run.get("head_repository", {}).get("full_name") == REPO, "untrusted integration run")
    file = get("contents/" + WORKFLOW + "?ref=" + revision)
    require(file.get("sha") == workflow_blob, "workflow differs from root-reviewed version")
    jobs = get("actions/runs/" + run_id + "/jobs?per_page=100")
    require(jobs.get("total_count") == len(jobs.get("jobs", [])), "incomplete job evidence")
    verified = [j for j in jobs["jobs"] if j.get("name") == "integration-checks"]
    require(len(verified) == 1 and verified[0].get("head_sha") == revision and
            verified[0].get("status") == "completed" and verified[0].get("conclusion") == "success",
            "required exact-revision integration checks did not pass")
    prod = get("actions/workflows/deploy.yml/runs?branch=main&per_page=100")
    require(all(r.get("status") == "completed" for r in prod.get("workflow_runs", [])),
            "production release is in progress or awaiting approval")


def main():
    revision, expected, run_id = sys.argv[1:]
    config = Path("/etc/gravitas-workspace-staging")
    marker = config / "integration-workflow-blob"
    require(config.resolve() == config and config.stat().st_uid == 0 and not config.stat().st_mode & 0o022,
            "unsafe staging config")
    require(not marker.is_symlink() and marker.stat().st_uid == 0 and marker.stat().st_mode & 0o777 == 0o600,
            "missing root-reviewed workflow registration")
    require(not (config / "qa-hold").exists() and not (config / "qa-hold").is_symlink()
            and not (config / "qa-release").exists() and not (config / "qa-release").is_symlink(),
            "a QA hold or manual release window is active")
    require((config / "deployments" / (expected + ".json")).is_file(), "missing rollback receipt for active revision")
    verify(revision, expected, run_id, marker.read_text().strip())
    print(f"staging_integration_authorized={revision}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit("Staging integration denied: " + str(exc)) from None
