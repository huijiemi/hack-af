"""Publish a sanitized sponsor snapshot from the protected dev workflow only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cloud_policy, improve_publish as publish
from tools.cloud_client import ISSUES, PROJECT, SPONSOR_ISSUE
from tools.cloud_quota import Declined, actions_bot
from tools.cloud_workflow import sponsor_settings

THREAD = f"{ISSUES}/{SPONSOR_ISSUE}"
WORKFLOW = ".github/workflows/cloud-policy.yml"
# Leave room for scheduler jitter around the second six-hour check.
RENEW_AFTER = timedelta(hours=11)


def _run(api, env, now):
    event = env["GITHUB_EVENT_NAME"]
    run_id = env["GITHUB_RUN_ID"]
    if not (env["GITHUB_REPOSITORY"] == PROJECT and env["GITHUB_REF"] == "refs/heads/dev"
            and env["GITHUB_REF_PROTECTED"] == "true" and env["GITHUB_RUN_ATTEMPT"] == "1"
            and env["GITHUB_WORKFLOW_REF"] == f"{PROJECT}/{WORKFLOW}@refs/heads/dev"
            and event in ("push", "schedule", "workflow_dispatch")
            and re.fullmatch(r"[1-9][0-9]{0,19}", run_id)
            and "QUICK_USERS" in env and "QUICK_PAUSED" in env):
        raise ValueError("Untrusted refresh context")
    run = api.api(f"repos/{PROJECT}/actions/runs/{run_id}")
    stamp = run["created_at"]
    if not (run["id"] == int(run_id) and run["run_attempt"] == 1 and run["event"] == event
            and run["path"] == WORKFLOW and run["head_branch"] == "dev"
            and run["head_sha"] == env["GITHUB_SHA"] and re.fullmatch(cloud_policy.STAMP, stamp)
            and timedelta(0) <= now - datetime.fromisoformat(stamp) < timedelta(hours=1)):
        raise ValueError("Stale or mismatched refresh run")
    return run["id"], stamp


def _needed(api, owner, now, stamp, settings):
    # Fail on incomplete reads. Only after a complete scan may we replace a
    # missing, expired or damaged announcement with a new observation.
    directive, _, auto, notice = cloud_policy.latest(api, THREAD, owner, now)
    if notice and notice["created_at"] >= stamp and settings is not None:
        return False
    if directive:
        if directive["created_at"] >= stamp:
            return False
        if (directive["body"] == cloud_policy.PAUSE and settings is not None
                and now - datetime.fromisoformat(directive["created_at"]) < cloud_policy.MAX_AGE):
            return False
    if not auto:
        return True
    try:
        previous = cloud_policy.parse_auto(auto, THREAD, now)
    except ValueError:
        return True
    if previous["as_of"] >= stamp:
        return False
    if directive and directive["created_at"] >= previous["as_of"]:
        return True
    if notice and notice["created_at"] >= previous["as_of"] and settings is not None:
        return True
    if datetime.fromisoformat(stamp) - datetime.fromisoformat(previous["as_of"]) >= RENEW_AFTER:
        return True
    # Compare public fields only. Rotating one restricted ID for another
    # changes neither the announcement nor the client's access decision.
    if settings is None:
        return previous["status"] != "paused"
    users, user, project, intro = settings
    return (previous["status"] != "open" or previous["access"] != ("restricted" if users else "default")
            or previous["user_limit"] != user or previous["project_limit"] != project
            or previous["intro_limit"] != intro)


def refresh(api, env, now):
    run_id, stamp = _run(api, env, now)
    repo = api.api(f"repos/{PROJECT}")
    owner = repo["owner"]["id"]
    issue = api.api(THREAD)
    if not (repo["full_name"] == PROJECT and repo["default_branch"] == "dev"
            and type(owner) is int and owner > 0 and issue["number"] == SPONSOR_ISSUE
            and issue["url"] == "https://api.github.com/" + THREAD and "pull_request" not in issue
            and issue["state"] == "open" and issue["locked"] is False):
        raise ValueError("Sponsor issue unavailable")

    paused = env["QUICK_PAUSED"].lower()
    invalid = paused not in ("", "true", "false")
    try:
        settings = None if paused == "true" or invalid else sponsor_settings(env)
    except Declined:
        # Invalidate an earlier open snapshot without publishing the raw setting.
        settings, invalid = None, True
    needed = _needed(api, owner, now, stamp, settings)
    if needed:
        body = cloud_policy.render_auto(run_id, stamp, settings)
        if publish._tip(api, PROJECT, "dev") != env["GITHUB_SHA"]:
            raise ValueError("The default branch moved")
        receipt = api.api(THREAD + "/comments", {"body": body})
        if not (actions_bot(receipt["user"]) and receipt["issue_url"] == issue["url"]
                and receipt["body"].replace("\r\n", "\n") == body):
            raise ValueError("Cannot confirm policy publication")
    if invalid:
        raise ValueError("Invalid sponsor settings")
    return needed


if __name__ == "__main__":
    try:
        changed = refresh(publish.GitHub(), os.environ, datetime.now(timezone.utc))
        print("Published sponsor policy." if changed else "No sponsor update needed.")
    except Exception:
        sys.exit("Policy refresh failed. Check the dev run, issue #32 and sponsor settings.")
