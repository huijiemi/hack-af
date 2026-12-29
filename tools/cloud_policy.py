"""Public sponsor policy on the request thread. Never publish the allowlist."""
from __future__ import annotations

from datetime import datetime, timedelta
import re

from tools.cloud_quota import actions_bot, comments, parse_intro_limit

REFRESH = "/hack-af quick policy"
PAUSE = "/hack-af policy paused"
PAUSED_DETAIL = ("Sponsored {tier} runs are paused. Nothing was queued or charged. "
                 "After reopening, check availability and submit a fresh request. "
                 "This request will not run automatically.")
RUN_MARKER = re.compile(r"<!-- hack-af-(quick|full):([1-9][0-9]{0,19}) -->")
MAX_AGE = timedelta(hours=24)
STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
DAILY = r"([1-9][0-9]*|unlimited)"
LIMITS = re.compile(rf"Access (default|restricted) · User/day {DAILY} · Project/day {DAILY} · "
                    r"Newcomer total (0|[1-9][0-9]*|unlimited)")


def render(request_id, created_at, settings):
    """Bind the observation to the original owner request, even if the job queued."""
    if type(request_id) is not int or not 0 < request_id < 10**20 or not re.fullmatch(STAMP, created_at):
        raise ValueError("Invalid policy request")
    users, user, project, intro = settings
    access = "restricted" if users else "default"
    limits = (f"Access {access} · User/day {user or 'unlimited'} · Project/day {project or 'unlimited'}"
              f" · Newcomer total {intro if intro is not None else 'unlimited'}")
    if not LIMITS.fullmatch(limits):
        raise ValueError("Invalid sponsor limits")
    return (f"<!-- hack-af-policy:v1 {request_id} -->\n"
            f"Run on Harbor · open · {created_at}\n{limits}")


def paused_reply(request_id, tier="quick"):
    if tier not in ("quick", "full"):
        raise ValueError("Invalid sponsored tier")
    return (f"<!-- hack-af-{tier}:{request_id} -->\nHack-AF {tier} · declined\n\n"
            f"{PAUSED_DETAIL.format(tier=tier)}")


def paused_policy(request_id, created_at):
    return f"<!-- hack-af-policy:v1 {request_id} -->\nHack-AF quick · paused · {created_at}"


def _check(row, url):
    stamp = row["created_at"]
    if (row["issue_url"] != url or type(row["id"]) is not int or not 0 < row["id"] < 10**20
            or stamp != row["updated_at"] or not re.fullmatch(STAMP, stamp)):
        raise ValueError("Unverified policy comment")
    return datetime.fromisoformat(stamp)


def read(api, thread, owner_id, now):
    """Only the latest owner directive can authorize a matching Actions reply."""
    url = "https://api.github.com/" + thread
    directive = reply = None
    paused_request, notice = 0, None
    # GitHub lists issue comments in ascending ID order. Include yesterday's
    # policy across midnight, independently of the daily reservation window.
    for row in comments(api, thread + "/comments", since=now - MAX_AGE):
        author = row.get("user") or {}
        body = row.get("body") or ""
        if (body in (REFRESH, PAUSE) and author.get("type") == "User"
                and author.get("id") == owner_id):
            directive, reply = row, None
        elif actions_bot(author):
            body = body.replace("\r\n", "\n")
            marker = RUN_MARKER.fullmatch(body.partition("\n")[0])
            if marker and body == paused_reply(marker[2], marker[1]) and int(marker[2]) > paused_request:
                paused_request, notice = int(marker[2]), row
            elif directive and body.startswith(f"<!-- hack-af-policy:v1 {directive['id']} -->"):
                if reply is not None:
                    raise ValueError("Ambiguous sponsor policy")
                reply = row
    # A trusted decline can stop sharing, never open it. Compare request IDs,
    # so a delayed reply to a pre-reopening request cannot undo a new refresh.
    if notice and (not directive or paused_request > directive["id"]):
        if paused_request >= notice["id"]:
            raise ValueError("Invalid pause notice")
        directive = notice
    if not directive:
        raise ValueError("No current sponsor policy")
    created = _check(directive, url)
    age = now - created
    if not timedelta(0) <= age < MAX_AGE:
        raise ValueError("Expired or future sponsor policy")
    source = url.replace("api.github.com/repos/", "github.com/") + "#issuecomment-"
    meta = dict(as_of=directive["created_at"], age_seconds=int(age.total_seconds()))
    if directive is notice or directive["body"] == PAUSE:
        return dict(**meta, source=source + str(directive["id"]), status="paused")
    if (not reply or not created <= _check(reply, url) <= now or reply["id"] <= directive["id"]):
        raise ValueError("No current policy reply")
    body = reply["body"].replace("\r\n", "\n")
    if body == paused_policy(directive["id"], directive["created_at"]):
        return dict(**meta, source=source + str(reply["id"]), status="paused")
    match = LIMITS.fullmatch(body.rsplit("\n", 1)[-1])
    if not match:
        raise ValueError("Invalid policy reply")
    access, *limits = match.groups()
    user, project, intro = map(parse_intro_limit, limits)
    settings = (access == "restricted", user, project, intro)
    # An unexpired reply from before the rename still carries the old heading.
    expected = render(directive["id"], directive["created_at"], settings)
    if body not in (expected, expected.replace("Run on Harbor · open", "Hack-AF quick · open", 1)):
        raise ValueError("Policy reply does not match the refresh")
    return dict(**meta, source=source + str(reply["id"]), status="open", access=access,
                user_limit=user, project_limit=project, intro_limit=intro)
