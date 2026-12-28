"""Maintainer review of research handoffs. All GitHub operations are read-only."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempts, community, dev_branch, improve_publish, revisions, trial_links
from tools.attempts import require


def _baseline(branch):
    ref = dev_branch.ref(branch, for_pr=True)
    return set(revisions._git(ROOT, "rev-list", "--first-parent", ref, "--").decode().splitlines())


def check(branch=None):
    folder = attempts.ARCHIVE
    require(folder.resolve(strict=True) == folder and folder.is_dir(), "Unexpected archive directory")
    names = {path.name for path in folder.iterdir()} - {"README.md"}
    require(names == {key + ".json" for key in attempts.REVIEWED},
            "Review every archive file and its digest, including missing pins")
    records = attempts.reviewed()
    if branch:
        line = _baseline(branch)
        require(all(item["base_commit"] in line for item in records), "Unknown development baseline")
    return {"status": "checked", "attempts": len(records)}


def _verify_pr(client, record):
    e = record["evidence"]
    if "pr" not in e:
        return
    project = community.PROJECT
    pr = client.api(f"repos/{project}/pulls/{e['pr']}")
    require(pr["number"] == e["pr"] and pr["base"]["repo"]["full_name"].lower() == project
            and pr["base"]["ref"] == dev_branch.TARGET and pr["user"]["id"] == record["author_id"],
            "PR author or target mismatch")
    # An original PR head can move later. Check the original versioned trial reference.
    require(any(ref["source"] == "local" and ref["base_commit"] == record["base_commit"]
                and all(ref[k] == e[k] for k in ("trial_id", "task_digest", "candidate_commit", "patch_sha256"))
                for ref in trial_links.references(client, project, pr)),
            "Missing matching trial reference on the attributed PR")


def stage(client, task, issue, comment, *, branch=dev_branch.DEFAULT, accept_sha256=None):
    title = community.issue_title(task)
    attempts.number(issue)
    attempts.number(comment)
    target = client.api(f"{community.ISSUES}/{issue}")
    require(community._research_title(target) == title and target["number"] == issue,
            "Expected an owner research issue for the selected task")
    response = client.api(f"{community.ISSUES}/comments/{comment}")
    row = attempts.from_comment(response, task, issue)
    require(row and row["comment"] == comment, "Missing, edited or mismatched research comment")
    require(row["base_commit"] in _baseline(branch), "Unknown development baseline")
    attempts.ordered([*attempts.reviewed(), row])
    _verify_pr(client, row)
    data = attempts.encode(row)
    digest = sha256(data).hexdigest()
    name = row["attempt_id"] + ".json"
    if accept_sha256 is None:
        return dict(status="pending_review", record=row, sha256=digest, written=False)
    require(accept_sha256 == digest, "Source changed. Repeat review.")
    directory = attempts.ARCHIVE
    require(directory.resolve(strict=True) == directory, "Unexpected archive directory")
    path = directory / name
    if os.path.lexists(path):
        require(attempts.read(directory, name) == data, "Different archive file already exists")
        written = False
    else:
        with path.open("xb") as stream:
            stream.write(data)
        written = True
    return dict(status="pending_pin", file="records/attempts/" + name, written=written,
                pin={row["attempt_id"]: digest})


def main():
    parser = argparse.ArgumentParser(prog="hack-af attempts", description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    verify = subs.add_parser("check", allow_abbrev=False, help="Verify the complete local archive")
    verify.add_argument("--branch", help="Also check against the local first-parent history of remote/dev")
    prepare = subs.add_parser("stage", allow_abbrev=False, help="Read one source comment for manual review")
    prepare.add_argument("task")
    prepare.add_argument("--issue", required=True, type=int)
    prepare.add_argument("--comment", required=True, type=int)
    prepare.add_argument("--branch", default=dev_branch.DEFAULT)
    prepare.add_argument("--accept-sha256", help="Write the reviewed file locally, pending a separate pin and PR")
    args = parser.parse_args()
    try:
        if args.action == "check":
            result = check(args.branch)
        else:
            result = stage(improve_publish.GitHub(), args.task, args.issue, args.comment,
                           branch=args.branch, accept_sha256=args.accept_sha256)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, improve_publish.PublishError) as exc:
        parser.error(str(exc))
    except (AttributeError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError):
        parser.error("Cannot verify the research source or local archive")


if __name__ == "__main__":
    main()
