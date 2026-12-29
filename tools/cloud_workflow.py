"""Trusted issue-comment handler. No model credentials or candidate checkout."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import cloud_policy, cloud_task, improve_publish as publish, tiers
from tools.cloud_client import ISSUES, PROJECT, SPONSOR_ISSUE, parse_request, status_command
from tools.cloud_quota import (BOT_ID, FULL_MARKER, Declined, actions_bot, availability,
                               can_reserve, comments, parse_intro_limit)
from tools.hub_sync import ORG


def task_path(work, tier):
    return work / cloud_task.task_name(tier).split("/")[-1]


def daily_limit(value, name):
    if value in ("", "0"):
        return None
    if re.fullmatch(r"[1-9][0-9]*", value):
        try:
            return int(value)
        except ValueError:  # Exceeds Python's integer conversion limit.
            pass
    raise Declined(f"Invalid {name}. Ask a maintainer to set 0 or a positive integer.")


def sponsor_settings(env):
    """The existing workflow forwards HACK_AF_QUICK_USERS as QUICK_USERS."""
    users = env.get("QUICK_USERS", "")
    user = project = intro = ""
    if ";" in users:
        match = re.fullmatch(r"([^;]+)(?:;user=([0-9]+);project=([0-9]+))?"
                             r"(?:;intro=([0-9]+|unlimited))?", users)
        if not match:
            raise Declined("Invalid HACK_AF_QUICK_USERS settings. Ask a maintainer to check them.")
        users, user, project, intro = match.groups("")
        if users == "default":
            users = ""
    if users and not re.fullmatch(r"[1-9][0-9]{0,19}(?:,[1-9][0-9]{0,19})*", users):
        raise Declined("Invalid HACK_AF_QUICK_USERS list. Ask a maintainer to check it.")
    # Permit separate settings when the owner binds them in the workflow.
    user_limit = daily_limit(env.get("HACK_AF_USER_LIMIT") or user, "HACK_AF_USER_LIMIT")
    project_limit = daily_limit(env.get("HACK_AF_PROJECT_LIMIT") or project, "HACK_AF_PROJECT_LIMIT")
    separate = env.get("HACK_AF_QUICK_INTRO_LIMIT", "")
    if separate and intro and separate != intro:
        raise Declined("Conflicting HACK_AF_QUICK_INTRO_LIMIT and HACK_AF_QUICK_USERS settings.")
    try:
        intro_limit = parse_intro_limit(separate or intro or "1")
    except ValueError:
        name = "HACK_AF_QUICK_INTRO_LIMIT" if separate else "HACK_AF_QUICK_USERS"
        raise Declined(f"Invalid {name}. Check the introductory limit.") from None
    return users, user_limit, project_limit, intro_limit


def public_pool(event, env):
    """A configured allowlist always overrides automatic access, even when public."""
    return (event["repository"].get("private") is False
            and not sponsor_settings(env)[0]
            and event["comment"]["user"]["id"] != event["repository"]["owner"]["id"])


def require(ok, reason):
    if not ok:
        raise Declined(reason)


def request(event, env):
    issue, comment, repo = event["issue"], event["comment"], event["repository"]
    actor = comment["user"]
    if not (env["GITHUB_EVENT_NAME"] == "issue_comment" and event["action"] == "created"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and env["GITHUB_REF"] == "refs/heads/dev"
            and env["GITHUB_REF_PROTECTED"] == "true" and repo["default_branch"] == "dev"
            and repo["full_name"] == env["GITHUB_REPOSITORY"] == PROJECT
            and "pull_request" not in issue and issue["state"] == "open"
            and env["QUICK_ISSUE"] == str(SPONSOR_ISSUE)
            and str(issue["number"]) == env["QUICK_ISSUE"]
            and actor["type"] == "User" and actor["id"] == event["sender"]["id"]
            and str(actor["id"]) == env["GITHUB_ACTOR_ID"]
            and actor["login"] == env["GITHUB_ACTOR"]
            and all(type(x) is int and 0 < x < 10**20 for x in (comment["id"], actor["id"]))):
        raise ValueError("Untrusted event")
    return comment["id"], actor["id"]


def authorize(event, env):
    _, uid = request(event, env)
    return authorize_request(event, env, uid)


def authorize_request(event, env, uid):
    """Shared policy for validated webhook and scheduler identities."""
    actor = event["comment"]["user"]["login"]
    users = sponsor_settings(env)[0]
    collaborator = (not users and event["repository"].get("private") is True
                    and event["comment"].get("author_association") in ("COLLABORATOR", "MEMBER"))
    require(uid == event["repository"]["owner"]["id"] or collaborator or public_pool(event, env) or
            str(uid) in users.split(","),
            "Ask a maintainer to enable Run on Harbor for your GitHub account.")
    try:
        repo, branch, base, head, tier = parse_request(event["comment"]["body"])
    except ValueError:
        raise Declined("Use the single request line printed by `hack-af harbor plan`.") from None
    require(base == env["GITHUB_SHA"], "Refresh dev and submit a new candidate based on that commit.")
    if public_pool(event, env):
        require(repo.lower() == actor.lower() + "/hack-af", "Use a topic branch on your own public direct fork.")
    require(repo.lower() in {PROJECT, actor.lower() + "/hack-af"},
            "Use an upstream topic branch or your own direct fork.")
    return repo, branch, base, head, tier


def live_request(api, event):
    issue, comment = event["issue"], event["comment"]
    thread = f"{ISSUES}/{issue['number']}"
    info = api.api(thread)
    current = api.api(f"{ISSUES}/comments/{comment['id']}")
    require(info["state"] == "open" and not info["locked"] and "pull_request" not in info
            and info["url"] == current["issue_url"] == "https://api.github.com/" + thread
            and current["id"] == comment["id"] and current["user"]["id"] == comment["user"]["id"]
            and current["user"]["type"] == "User" and current["created_at"] == comment["created_at"]
            and current["body"] == comment["body"] and current["updated_at"] == comment["updated_at"],
            "The issue or request changed. Use a new request.")


def already_handled(api, comment, *, include_slot=True):
    """Match the original comment, even across UTC days or a lost POST response."""
    cid = comment["id"]
    markers = (f"<!-- hack-af-quick:{cid} -->", f"<!-- hack-af-full:{cid} -->",
               f"<!-- hack-af-policy:v1 {cid} -->")
    path = f"{ISSUES}/{SPONSOR_ISSUE}/comments"
    for row in comments(api, path, since=datetime.fromisoformat(comment["created_at"])):
        if not actions_bot(row.get("user") or {}) or row["id"] <= cid:
            continue
        body = row.get("body") or ""
        if body.startswith(markers) or (include_slot and body.startswith(f"<!-- hack-af-slot:v1 {cid} ")):
            return True
    return False


def paused(event, env):
    """A separate job can only reply to #32. It needs no fork, quota or Harbor access."""
    cid, uid = request(event, env)
    comment = event["comment"]
    if env.get("QUICK_PAUSED", "").lower() != "true" or "HARBOR_API_KEY" in env:
        raise ValueError("Unsafe pause context")
    if comment["created_at"] != comment["updated_at"]:
        return
    if comment["body"] == cloud_policy.REFRESH:
        if uid != event["repository"]["owner"]["id"]:
            return
        body = cloud_policy.paused_policy(cid, comment["created_at"])
    else:
        try:
            _, _, _, _, tier = parse_request(comment["body"])
        except ValueError:
            return
        body = cloud_policy.paused_reply(cid, tier)
    api = publish.GitHub()
    if already_handled(api, comment):
        return
    live_request(api, event)
    api.api(f"{ISSUES}/{SPONSOR_ISSUE}/comments", {"body": body})


def refresh_policy(mode, event, env, work):
    """The existing job only runs while open. Never set either ready output."""
    cid, uid = request(event, env)
    if uid != event["repository"]["owner"]["id"]:
        return
    if mode not in ("prepare", "reply"):
        raise ValueError("Invalid policy phase")
    marker = work / "policy"
    # The reply step can run even if make kit or prepare failed.
    if mode == "reply" and not marker.exists():
        return
    comment = event["comment"]
    require(comment["created_at"] == comment["updated_at"] and "QUICK_USERS" in env,
            "Cannot verify the policy request or settings.")
    api = publish.GitHub()
    if already_handled(api, comment):
        return
    live_request(api, event)
    require(publish._tip(api, PROJECT, "dev") == env["GITHUB_SHA"], "Refresh policy on current dev.")
    body = cloud_policy.render(cid, comment["created_at"], sponsor_settings(env))
    if mode == "prepare":
        work.mkdir(mode=0o700)
        marker.write_text(body, encoding="utf-8")
        return
    require(marker.read_text(encoding="utf-8") == body, "The policy changed. Request a new refresh.")
    marker.unlink()  # A lost response must not cause a second publication for this request.
    api.api(f"{ISSUES}/{SPONSOR_ISSUE}/comments", {"body": body})


def live(api, event, env):
    _, uid = request(event, env)
    require(not already_handled(api, event["comment"]), "This request was already handled. Check the earlier reply.")
    return live_candidate(api, event, env, uid)


def live_candidate(api, event, env, uid):
    repo, branch, base, head, tier = authorize_request(event, env, uid)
    live_request(api, event)
    if repo.lower() != PROJECT:
        fork = api.api("repos/" + repo, missing=True)
        require(fork is not None, "The project cannot read that fork. Use an authorized upstream topic branch.")
        try:
            publish._validate_fork(fork, repo, PROJECT)
        except publish.PublishError:
            raise Declined("The candidate fork changed. Check your fork and submit a new request.") from None
        require(fork["private"] is event["repository"]["private"], "The fork visibility changed.")
        require(fork["owner"]["id"] == event["comment"]["user"]["id"], "Unexpected fork owner.")
    require(publish._tip(api, PROJECT, "dev") == base and publish._tip(api, repo, branch, missing=True) == head,
            "The candidate or dev moved. Refresh both branches and submit a new request.")
    return repo, branch, base, head, tier


def prepare(api, event, env, work):
    repo, branch, base, head, tier = live(api, event, env)
    check_limit(api, event, env, head, tier)
    stage(env, work, repo, branch, base, head, tier)


def stage(env, work, repo, branch, base, head, tier):
    require(publish._git(ROOT, "rev-parse", "HEAD").strip() == base.encode(),
            "The trusted checkout changed.")
    # Fetch a single branch into an internal ref. Do not update HEAD or the index.
    ref = "refs/hack-af/cloud-candidate"
    publish._git(ROOT, "-c", "fetch.fsckObjects=true", "fetch", "--no-tags",
                 "--no-recurse-submodules", "--no-write-fetch-head",
                 f"https://github.com/{repo}.git", f"refs/heads/{branch}:{ref}", token=env["GH_TOKEN"])
    require(publish._git(ROOT, "rev-parse", ref).strip() == head.encode(),
            "The candidate branch moved during fetch.")
    try:
        pin = cloud_task.build(ROOT, base, head, task_path(work, tier), tier=tier)
    except ValueError:
        raise Declined("Candidate rejected. Check the submission audit, file scope and current dev ancestry.") from None
    (work / "pin.json").write_text(json.dumps(pin))
    return pin


def check_limit(api, event, env, head, tier="quick"):
    cid, uid = request(event, env)
    return check_budget(api, event, env, cid, uid, head, tier)


def check_budget(api, event, env, cid, uid, head, tier, *, ledger=None):
    _, user_limit, project_limit, intro_limit = sponsor_settings(env)
    path = f"{ISSUES}/{env['QUICK_ISSUE']}/comments"
    budget = availability(api, path, datetime.now(timezone.utc), uid,
                          public=public_pool(event, env), cid=cid, head=head, tier=tier,
                          user_limit=user_limit, project_limit=project_limit, intro_limit=intro_limit,
                          ledger=ledger)
    require(can_reserve(budget), budget["reason"])
    return path


def validate_pin(pin, base, head, tier):
    require(pin["base_commit"] == base and pin["candidate_commit"] == head
            and pin["tier"] == tier and type(pin["limit"]) is int and pin["limit"] == tiers.SIZES[tier]
            and type(pin["seed"]) is int and pin["seed"] == 42,
            "Prepared inputs changed.")
    return pin


def prepared(work, base, head, tier):
    return validate_pin(json.loads((work / "pin.json").read_text()), base, head, tier)


def reserve(api, event, env, work):
    cid, uid = request(event, env)
    _, _, base, head, tier = live(api, event, env)
    prepared(work, base, head, tier)
    path = check_limit(api, event, env, head, tier)
    marker = FULL_MARKER + "\n" if tier == "full" else ""
    body = (f"<!-- hack-af-slot:v1 {cid} {uid} {head} -->\n"
            f"{marker}Run on Harbor · Reserved one project-funded {tier} comparison for [request {cid}]"
            f"(https://github.com/{PROJECT}/issues/{env['QUICK_ISSUE']}#issuecomment-{cid}).\n\n"
            f"Track it with `{status_command(cid, tier)}`.")
    receipt = api.api(path, {"body": body})
    require(receipt["user"]["id"] == BOT_ID and receipt["body"] == body,
            "Could not verify the project reservation.")
    (work / "reserved").write_text(str(cid))


def launch(event, env, work):
    from tools import cloud_hub

    cid, _ = request(event, env)
    _, _, base, head, tier = authorize(event, env)
    pin = prepared(work, base, head, tier)
    if ((work / "reserved").read_text() != str(cid)
            or not env.get("HARBOR_API_KEY") or env.get("GH_TOKEN") or env.get("GITHUB_TOKEN")):
        raise ValueError("Unsafe launch context")
    try:
        result = cloud_hub.run(task_path(work, tier), organization=ORG, request_id=str(cid),
                               base=base, candidate=head, submission_sha256=pin["submission_sha256"], tier=tier)
    except cloud_hub.QuickHubError as exc:
        sys.exit(str(exc))
    (work / "score.json").write_text(json.dumps(result, allow_nan=False))


def summary(result, base, head, tier="quick"):
    # Never reflect text, logs, file names or links supplied by the sandbox.
    limits = tuple(tiers.SIZES.values()) if tier == "full" else (tiers.SIZES["quick"],)
    panels = result["panels"] if tier == "full" else [result]
    advisory = "Only the independent 1,000-case GitHub Actions check can qualify a predictor PR."
    incomplete = False
    rows = []
    for n, panel in zip(limits, panels, strict=True):
        a, b, delta = (panel[k] for k in ("base_mean", "candidate_mean", "delta"))
        va, vb, w, t, loss = (panel[k] for k in ("base_valid", "candidate_valid", "win", "tie", "loss"))
        if not ((tier == "quick" or panel["limit"] == n)
                and all(type(x) in (float, int) and math.isfinite(x) for x in (a, b, delta))
                and 0 <= a <= 1 and 0 <= b <= 1 and abs(b - a - delta) < 1e-10
                and all(type(x) is int and 0 <= x <= n for x in (va, vb, w, t, loss))
                and w + t + loss == n):
            raise ValueError("Invalid score")
        incomplete |= va != n or vb != n
        counts = " · ".join(f"{x} {one if x == 1 else many}" for x, one, many in
                            ((w, "win", "wins"), (t, "tie", "ties"), (loss, "loss", "losses")))
        rows.append(f"| {n:,} | {a:.7f} | {b:.7f} | {delta:+.7f} | {va}/{n} | {vb}/{n} | {counts} |")
    warning = "**Incomplete.** Invalid predictions count as zero.\n\n" if incomplete else ""
    scope = "cumulative prefixes of one paired run" if tier == "full" else "12 paired cases"
    detail = (f"{warning}Public development only · seed 42 · {scope}\n\n"
              f"dev `{base}` · Candidate `{head}`\n\n"
              "| First cases | dev mean TM-score | Candidate mean TM-score | Δ | dev valid | Candidate valid | Paired outcomes |\n"
              "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |\n"
              + "\n".join(rows) + "\n\n" + advisory)
    # Older quick clients know only completed/declined/failed.
    return ("incomplete" if incomplete and tier == "full" else "completed"), detail


def reply(api, event, env, work):
    cid, _ = request(event, env)
    if already_handled(api, event["comment"], include_slot=False):
        return
    # Even declined requests need a typed reply. Never echo the raw command.
    tier = "full" if event["comment"]["body"].startswith("/hack-af full ") else "quick"
    state = "failed"
    detail = f"No verified {tier} result. Ask a maintainer to check the run before resubmitting."
    if (work / "declined").exists():
        state, detail = "declined", (work / "declined").read_text()
    elif (work / "score.json").exists():
        _, _, base, head, tier = authorize(event, env)
        try:
            result = json.loads((work / "score.json").read_text())
            state, detail = summary(result, base, head, tier)
        except (KeyError, TypeError, ValueError, OverflowError):
            state = "incomplete" if tier == "full" else "failed"
    elif tier == "full" and (work / "reserved").exists():
        state = "incomplete"
    api.api(f"{ISSUES}/{env['QUICK_ISSUE']}/comments", {
        "body": f"<!-- hack-af-{tier}:{cid} -->\nHack-AF {tier} · {state}\n\n{detail}"})


def main(mode):
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    if mode == "paused":
        return paused(event, env)
    if env.get("QUICK_PAUSED", "").lower() == "true":
        raise ValueError("Paid phases disabled while paused")
    work = Path(env["RUNNER_TEMP"]) / "cloud-quick"
    if event["comment"]["body"] == cloud_policy.REFRESH:
        return refresh_policy(mode, event, env, work)
    request(event, env)
    if mode == "launch":
        launch(event, env, work)
    elif mode == "reply":
        reply(publish.GitHub(), event, env, work)
    elif mode in ("prepare", "reserve"):
        if mode == "prepare":
            work.mkdir(mode=0o700)
        try:
            (prepare if mode == "prepare" else reserve)(publish.GitHub(), event, env, work)
        except Declined as exc:
            (work / "declined").write_text(str(exc))
            return
        with open(env["GITHUB_OUTPUT"], "a") as stream:
            print("ready=true", file=stream)
    else:
        raise ValueError("Invalid phase")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        sys.exit("Run on Harbor stopped. Check project access, configuration and the run phase.")
