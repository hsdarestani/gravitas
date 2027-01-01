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
ACTORS = {"hsdarestani", "kiaa-raad"}
PROTECTED = (".github", "ops", "backend/requirements.txt",
             "backend/gravitas_backend/workspace_staging_settings.py")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def api(path):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "graviquest-staging-integration"})
    with urllib.request.urlopen(req, timeout=15) as result:
        require(urllib.parse.urlsplit(result.geturl()).hostname == "api.github.com", "unexpected API redirect")
        return json.load(result)


def verify_protected_tree(revision, approved, get):
    """Compare Git object IDs to root-enrolled trust boundaries, not PR code."""
    require(set(approved) == set(PROTECTED) and all(SHA.fullmatch(x) for x in approved.values()),
            "invalid protected-tree registration")
    root = get("git/commits/" + revision)["tree"]["sha"]
    cache = {}

    def entry(tree, path):
        if tree not in cache:
            result = get("git/trees/" + tree)
            require(result.get("truncated") is False, "incomplete protected-tree evidence")
            cache[tree] = {node["path"]: node for node in result["tree"]}
        node = cache[tree][path[0]]
        if len(path) == 1:
            return node["sha"]
        require(node["type"] == "tree", "invalid protected path")
        return entry(node["sha"], path[1:])

    for path, digest in approved.items():
        require(entry(root, path.split("/")) == digest,
                "protected infrastructure changed: " + path)


def verify(revision, expected, run_id, workflow_blob, approved, get=api):
    require(all(SHA.fullmatch(x) for x in (revision, expected, workflow_blob)) and RUN.fullmatch(run_id), "invalid immutable evidence")
    require(revision != expected, "candidate already active")
    quoted = urllib.parse.quote(BRANCH, safe="")
    ref = get("git/ref/heads/" + quoted)
    require(ref.get("object", {}).get("sha") == revision, "candidate is not current integration tip")
    branch_rules = get("rules/branches/" + quoted)
    rules = {r["type"]: r.get("parameters", {}) for r in branch_rules}
    require({"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= rules.keys(), "integration branch lacks protected merge/check rules")
    # Ordinary PRs require no human approval. Root-pinned infrastructure remains owner-controlled.
    verify_protected_tree(revision, approved, get)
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
    require(run.get("actor", {}).get("login") in ACTORS and
            run.get("triggering_actor", {}).get("login") in ACTORS,
            "unauthorized integration actor")
    file = get("contents/" + WORKFLOW + "?ref=" + revision)
    require(file.get("sha") == workflow_blob, "workflow differs from root-reviewed version")
    jobs = get("actions/runs/" + run_id + "/jobs?per_page=100")
    require(jobs.get("total_count") == len(jobs.get("jobs", [])), "incomplete job evidence")
    for name in ("integration-checks", "trusted-release-checks"):
        verified = [j for j in jobs["jobs"] if j.get("name") == name]
        require(len(verified) == 1 and verified[0].get("head_sha") == revision and
                verified[0].get("status") == "completed" and verified[0].get("conclusion") == "success",
                "required exact-revision integration checks did not pass: " + name)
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
    manifest = config / "integration-protected-tree.json"
    require(not manifest.is_symlink() and manifest.stat().st_uid == 0 and
            manifest.stat().st_mode & 0o777 == 0o600, "missing root-reviewed infrastructure registration")
    verify(revision, expected, run_id, marker.read_text().strip(), json.loads(manifest.read_text()))
    print(f"staging_integration_authorized={revision}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit("Staging integration denied: " + str(exc)) from None
