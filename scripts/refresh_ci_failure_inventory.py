#!/usr/bin/env python3
"""Refresh the failure ledger from GitHub Actions without changing GitHub.

Requires authenticated GitHub CLI. Only metadata is fetched, never logs.
Run from any directory. Existing triage fields are preserved.
"""
import argparse
import csv
import datetime as dt
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "ci-failures"
FIELDS = ["run_id", "created_at_utc", "workflow", "event", "head_sha",
          "related_prs", "repair_reference_prs", "review_status", "pattern_ids",
          "run_url", "title"]


def api_page(repo, start, end, page):
    endpoint = f"repos/{repo}/actions/runs"
    result = subprocess.run(
        ["gh", "api", "--method", "GET", endpoint, "-f", "status=failure",
         "-f", f"created={start.isoformat()}..{end.isoformat()}",
         "-F", "per_page=100", "-F", f"page={page}"],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def get_range(repo, start, end):
    first = api_page(repo, start, end, 1)
    total = first["total_count"]
    if total >= 1000:
        if (end - start).total_seconds() <= 1:
            raise RuntimeError(f"Too many failures in {start}..{end}; narrow by workflow.")
        midpoint = start + (end - start) // 2
        midpoint = midpoint.replace(microsecond=0)
        if midpoint <= start:
            midpoint = start + dt.timedelta(seconds=1)
        yield from get_range(repo, start, midpoint)
        yield from get_range(repo, midpoint + dt.timedelta(seconds=1), end)
        return
    yield from first["workflow_runs"]
    for page in range(2, (total + 99) // 100 + 1):
        yield from api_page(repo, start, end, page)["workflow_runs"]


def row(run):
    return dict(zip(FIELDS, [
        str(run["id"]), run["created_at"], run.get("name", ""), run.get("event", ""),
        run["head_sha"], ";".join(str(p["number"]) for p in run.get("pull_requests", [])),
        "", "unreviewed", "", run["html_url"], run.get("display_title", ""),
    ]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="hsdarestani/gravitas")
    parser.add_argument("--since", required=True, type=dt.date.fromisoformat)
    parser.add_argument("--until", type=dt.date.fromisoformat,
                        default=dt.datetime.now(dt.timezone.utc).date())
    args = parser.parse_args()
    if args.until < args.since:
        parser.error("--until must be on or after --since")
    OUT.mkdir(parents=True, exist_ok=True)
    records = {}
    for path in OUT.glob("????-??.csv"):
        with path.open(newline="", encoding="utf-8") as file:
            for existing in csv.DictReader(file):
                records[existing["run_id"]] = existing
    before = len(records)
    day = args.since
    while day <= args.until:
        start = dt.datetime.combine(day, dt.time.min, dt.timezone.utc)
        end = start + dt.timedelta(days=1, seconds=-1)
        for run in get_range(args.repo, start, end):
            item = row(run)
            records.setdefault(item["run_id"], item)
        day += dt.timedelta(days=1)
    months = {}
    for item in records.values():
        months.setdefault(item["created_at_utc"][:7], []).append(item)
    for month, rows in months.items():
        path = OUT / f"{month}.csv"
        temp = path.with_suffix(".csv.tmp")
        with temp.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(sorted(rows, key=lambda x: (x["created_at_utc"], int(x["run_id"])), reverse=True))
        temp.replace(path)
    print(f"Recorded {len(records)} distinct failed runs ({len(records)-before} new).")
    print("Inspect new failures and update the playbook with cause, fix and verification.")


if __name__ == "__main__":
    main()
