"""Pin an open PR to the main commit that received a manual evaluation request."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.tiers import SIZES


def resolve(env):
    """Return only verified, single-line values for GitHub Actions step outputs."""
    if env["GITHUB_EVENT_NAME"] != "workflow_dispatch" or env["GITHUB_REF"] != "refs/heads/main":
        raise ValueError("Dispatch this workflow on main")
    number, tier = env["PR_NUMBER"], env["TIER"]
    if not re.fullmatch(r"[1-9][0-9]{0,9}", number) or tier not in ("extended", "full"):
        raise ValueError("Choose a positive PR number and either extended or full")

    repo = env["GITHUB_REPOSITORY"]
    raw = subprocess.check_output(
        ["gh", "api", f"repos/{repo}/pulls/{number}"], timeout=30, stdin=subprocess.DEVNULL)
    pr = json.loads(raw)
    base = pr["base"]
    if (pr["number"] != int(number) or pr["state"] != "open"
            or base["repo"]["full_name"] != repo or base["ref"] != "main"
            or base["sha"] != env["GITHUB_SHA"]):
        raise ValueError("Expected an open PR targeting this main commit. Dispatch again if main moved.")

    head, merge = pr["head"]["sha"], pr["merge_commit_sha"]
    if not all(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha)
               for sha in (base["sha"], head, merge)):
        raise ValueError("No current test merge. Check for conflicts or retry after GitHub updates the PR.")
    # Checkout must resolve this PR's merge ref to exactly this object. compare.py
    # independently verifies both parents before accepting its submission.
    return {"ref": f"refs/pull/{number}/merge", "head": head, "merge": merge, "limit": SIZES[tier]}


if __name__ == "__main__":
    try:
        for key, value in resolve(os.environ).items():
            print(f"{key}={value}")
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cannot resolve the requested PR: {exc}")
