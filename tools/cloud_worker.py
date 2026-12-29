"""One matrix member, with separate GitHub and Harbor steps on a fresh runner."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import cloud_dispatch as dispatch, cloud_hub, cloud_workflow as flow
from tools.cloud_queue import ID, Queue
from tools.cloud_quota import Declined

UNVERIFIED = "Harbor has stopped. No verified quick score is available. Check the run before resubmitting."
UNRESOLVED = "Waiting for Harbor confirmation. The slot remains reserved. Do not resubmit."


def prepare(api, event, env, run, cid, work):
    queue = Queue(api)
    item = queue.tickets.get(cid)
    if not item or not item.run:
        return
    work.mkdir(mode=0o700)
    if env["WORK_MODE"] == "recover":
        if not item.running or item.run == run:
            return
        # Reconciliation cannot stage a task or produce a new launch ticket.
        (work / "recover").write_text(str(cid))
    else:
        if item.run != run or item.running:
            return
        try:
            dispatch.enabled(env)
            _, revisions = dispatch.candidate(api, event, env, item)
            pin = flow.stage(env, work, *revisions)
            # Install and build can take time. Re-read both tips after staging.
            _, (_, _, base, head) = dispatch.candidate(api, event, env, item)
            flow.require((pin["base_commit"], pin["candidate_commit"]) == (base, head)
                         and (pin["tier"], pin["limit"], pin["seed"]) == ("quick", 12, 42),
                         "The staged comparison changed. Submit a new request.")
        except Declined as exc:
            queue.status(cid, "declined", str(exc))
            return
        # A durable intent must precede any possible submission. A lost reply
        # from this write can only strand capacity, never authorize another run.
        (work / "intent").touch()
        queue.status(cid, "running", f"Starting the reserved comparison for request {cid}.")
        (work / "reserved").write_text(str(cid))
    dispatch.output(env, ready="true")


def evaluate(env, cid, work):
    if env.get("GH_TOKEN") or env.get("GITHUB_TOKEN"):
        raise ValueError("Unsafe worker context")
    job_id = None
    if env["WORK_MODE"] == "launch":
        dispatch.enabled(env)
        grant = work / "reserved"
        if grant.read_text() != str(cid):
            raise ValueError("Missing grant")
        grant.unlink()  # Never submit twice, even if the step is repeated locally.
        if not env.get("HARBOR_API_KEY", "").strip():
            (work / "outcome").write_text("unsubmitted")
            raise ValueError("Missing Harbor credential")
        pin = json.loads((work / "pin.json").read_text())
        try:
            result = cloud_hub.run(work / flow.TASK, organization=flow.ORG, request_id=str(cid),
                                   base=pin["base_commit"], candidate=pin["candidate_commit"],
                                   submission_sha256=pin["submission_sha256"])
        except cloud_hub.QuickHubError as exc:
            if not exc.submission_possible:
                (work / "outcome").write_text("unsubmitted")
                return
            job_id = exc.job_id
        else:
            (work / "score.json").write_text(json.dumps(result, allow_nan=False))
            return
    elif not env.get("HARBOR_API_KEY") or (work / "recover").read_text() != str(cid):
        raise ValueError("Missing recovery marker")
    state = cloud_hub.reconcile(organization=flow.ORG, request_id=str(cid), job_id=job_id)
    (work / "outcome").write_text(state)


def reply(api, env, run, cid, work):
    queue = Queue(api)
    item = queue.tickets.get(cid)
    if not item or not item.run:
        return
    launching = env["WORK_MODE"] == "launch"
    if launching != (item.run == run):
        raise ValueError("Unexpected grant")
    if not item.running:
        if launching and not (work / "intent").exists():
            queue.status(cid, "failed", "Preparation failed before Harbor launch. Check the Actions run.")
        return
    score = work / "score.json"
    if launching and score.exists():
        pin = json.loads((work / "pin.json").read_text())
        detail = flow.summary(json.loads(score.read_text()), pin["base_commit"], pin["candidate_commit"])
        queue.status(cid, "completed", detail)
        return
    outcome = work / "outcome"
    state = outcome.read_text() if outcome.exists() else "unknown"
    if state == "cancelled":
        queue.status(cid, "cancelled", "Harbor confirmed cancellation.")
    elif state in ("finished", "failed"):
        queue.status(cid, "failed", UNVERIFIED)
    elif state == "unsubmitted" and launching:
        queue.status(cid, "failed", "The worker stopped before submitting to Harbor.")
    elif launching:
        queue.status(cid, "running", UNRESOLVED)
    if not launching and state in ("cancelled", "finished", "failed"):
        dispatch.output(env, released="true")


def main(mode):
    env = os.environ
    event, run = dispatch.context(env)
    if not re.fullmatch(ID, env["REQUEST_ID"]) or env["WORK_MODE"] not in ("launch", "recover"):
        raise ValueError("Invalid matrix member")
    cid = int(env["REQUEST_ID"])
    work = Path(env["RUNNER_TEMP"]) / "cloud-quick"
    if mode == "evaluate":
        evaluate(env, cid, work)
        return
    if env.get("HARBOR_API_KEY"):
        raise ValueError("Unexpected Harbor credential")
    if mode == "prepare":
        prepare(flow.publish.GitHub(), event, env, run, cid, work)
    elif mode == "reply":
        reply(flow.publish.GitHub(), env, run, cid, work)
    else:
        raise ValueError("Invalid worker phase")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Sponsored worker stopped. Check the run phase and reconcile any outstanding Harbor job.")
