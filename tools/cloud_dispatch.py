"""Short Actions critical sections for #32. Never run Harbor under the queue lock."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cloud_workflow as flow
from tools.cloud_queue import ID, SPONSORED, Queue, fingerprint, limits
from tools.cloud_quota import Declined

MAX_MATRIX = 256  # GitHub's expansion limit for one matrix, independent of pool capacity.
STALE = "The request was edited or removed. Refresh dev and submit a new request."
CANCELLED = "The Actions run ended before Harbor launch. Check your allowance before requesting again."


def context(env):
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if not (env["GITHUB_REPOSITORY"] == event["repository"]["full_name"] == flow.PROJECT
            and env["GITHUB_REF"] == "refs/heads/dev" and env["GITHUB_REF_PROTECTED"] == "true"
            and event["repository"]["default_branch"] == "dev"
            and env["GITHUB_EVENT_NAME"] in ("issue_comment", "workflow_dispatch", "schedule")
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["QUICK_ISSUE"] == str(flow.SPONSOR_ISSUE)
            and re.fullmatch(ID, env["GITHUB_RUN_ID"]) and "QUICK_USERS" in env):
        raise ValueError("Untrusted scheduler context")
    if env["GITHUB_EVENT_NAME"] == "issue_comment":
        flow.request(event, env)
    return event, int(env["GITHUB_RUN_ID"])


def output(env, **values):
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        for key, value in values.items():
            if "\n" in value or "\r" in value:
                raise ValueError("Invalid Actions output")
            print(f"{key}={value}", file=stream)


def enabled(env):
    if env.get("QUICK_PAUSED", "").lower() == "true":
        raise Declined("Sponsored evaluations are paused. Keep the candidate commit locally.")
    return limits(env)


def enqueue(api, event, env, run):
    cid, _ = flow.request(event, env)
    comment = event["comment"]
    if comment["body"] == flow.cloud_policy.REFRESH:
        if env.get("QUICK_PAUSED", "").lower() != "true":
            limits(env)
            work = Path(env["RUNNER_TEMP"]) / "policy"
            flow.refresh_policy("prepare", event, env, work)
            flow.refresh_policy("reply", event, env, work)
        return
    queue = Queue(api)
    if cid in queue.seen:
        return
    try:
        enabled(env)
        flow.require(comment["created_at"] == comment["updated_at"], STALE)
        *_, tier = flow.authorize(event, env)
        flow.live_request(api, event)
    except Declined as exc:
        tier = "full" if comment["body"].startswith("/hack-af full ") else "quick"
        queue.status(cid, "declined", str(exc), tier=tier)
        return
    queue.enqueue(comment, run, tier=tier)
    output(env, screen="true")


def screen(api, event, env):
    # Expensive fetch and audit are outside both serialized jobs. A slow earlier
    # preflight still occupies the front of this contributor's queue.
    try:
        enabled(env)
        work = Path(env["RUNNER_TEMP"]) / "screen"
        work.mkdir(mode=0o700)
        cid, uid = flow.request(event, env)
        item = Queue(api).tickets.get(cid)
        flow.require(item and item.source == int(env["GITHUB_RUN_ID"]) and item.uid == uid
                     and not item.ready and not item.run, "No pending preflight for this event.")
        _, revisions = candidate(api, event, env, item)
        flow.check_limit(api, event, env, revisions[3], item.tier)
        flow.stage(env, work, *revisions)
    except Declined as exc:
        output(env, reason=str(exc))
        return
    output(env, ready="true")


def candidate(api, event, env, item):
    """Recover identity from the accepted immutable comment, never the wake-up actor."""
    comment = api.api(f"{flow.ISSUES}/comments/{item.cid}", missing=True)
    flow.require(comment and comment["id"] == item.cid and comment["user"]["id"] == item.uid
                 and comment["user"]["type"] == "User" and comment["created_at"] == comment["updated_at"]
                 and fingerprint(comment) == item.digest, STALE)
    source = dict(comment=comment, repository=event["repository"], issue={"number": flow.SPONSOR_ISSUE})
    revisions = flow.live_candidate(api, source, env, item.uid)
    flow.require(revisions[4] == item.tier, STALE)
    return source, revisions


def interrupted(api, queue, run):
    """Only a completed Actions run can have orphaned work. Never expire a slot by age."""
    ids = {t.run or t.source for t in queue.tickets.values() if t.tier in SPONSORED and (t.run or not t.ready)}
    ended = set()
    for rid in sorted(ids - {run}):
        record = api.api(f"repos/{flow.PROJECT}/actions/runs/{rid}")
        if record["id"] != rid or record["repository"]["full_name"] != flow.PROJECT:
            raise ValueError("Unexpected run identity")
        if record["status"] == "completed":
            ended.add(rid)
    if not ended:
        return queue, []
    # The worker may have written 'running' or a final reply during the first scan.
    queue = Queue(api)
    recover = []
    for item in list(queue.tickets.values()):
        if item.tier not in SPONSORED or (item.run or item.source) not in ended or (item.ready and not item.run):
            continue
        if item.running:
            recover.append(item.cid)
        else:
            queue.status(item.cid, "cancelled", CANCELLED)
    return queue, recover


def schedule(api, event, env, run):
    queue = Queue(api)
    recover = []
    if env["GITHUB_EVENT_NAME"] == "issue_comment":
        cid, _ = flow.request(event, env)
        item = queue.tickets.get(cid)
        if not item or item.source != run or item.ready or item.run:
            return []
        if env.get("SCREEN_READY") != "true":
            reason = env.get("SCREEN_REASON")
            queue.status(cid, "declined" if reason else "failed", reason or "Candidate validation failed.")
        else:
            queue.status(cid, "queued", "Validation passed. Waiting for capacity.\n<!-- hack-af-ready:v1 -->")
    else:
        queue, recover = interrupted(api, queue, run)
    jobs = [dict(cid=str(cid), mode="recover") for cid in recover[:MAX_MATRIX]]
    if not any(t.ready and not t.run for t in queue.tickets.values()):
        return jobs
    try:
        project, user = enabled(env)
    except Declined as exc:
        # Existing work may still be reconciled during a pause.
        print(f"New grants suspended. {exc}", file=sys.stderr)
        return jobs
    # A delayed wake-up on old dev must not invalidate requests on newer dev.
    if flow.publish._tip(api, flow.PROJECT, "dev") != env["GITHUB_SHA"]:
        return jobs
    while len(jobs) < MAX_MATRIX and (item := queue.next(project, user)):
        try:
            source, (_, _, _, head, tier) = candidate(api, event, env, item)
            # Read our own receipts even before the list endpoint catches up.
            flow.check_budget(api, source, env, item.cid, item.uid, head, tier, ledger=queue.rows)
        except Declined as exc:
            queue.status(item.cid, "declined", str(exc))
            continue
        queue.reserve(item, head, run)
        jobs.append(dict(cid=str(item.cid), mode="launch"))
    return jobs


def main(mode):
    env = os.environ
    event, run = context(env)
    if env.get("HARBOR_API_KEY"):
        raise ValueError("Unexpected Harbor credential")
    api = flow.publish.GitHub()
    if mode == "enqueue":
        enqueue(api, event, env, run)
    elif mode == "screen":
        screen(api, event, env)
    elif mode == "schedule":
        jobs = schedule(api, event, env, run)
        output(env, jobs=json.dumps(jobs, separators=(",", ":")),
               launched=str(any(j["mode"] == "launch" for j in jobs)).lower())
    else:
        raise ValueError("Invalid scheduler phase")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Sponsor scheduling stopped. Check protected dev, Actions variables and the #32 ledger.")
