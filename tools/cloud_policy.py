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
AUTO = re.compile(rf"<!-- hack-af-policy:v2 ([1-9][0-9]{{0,19}}) -->\n"
                  rf"Sponsor policy · (open|paused) · ({STAMP})(?:\n([^\n]+))?")


def _limits(settings):
    users, user, project, intro = settings
    access = "restricted" if users else "default"
    limits = (f"Access {access} · User/day {user or 'unlimited'} · Project/day {project or 'unlimited'}"
              f" · Newcomer total {intro if intro is not None else 'unlimited'}")
    if not LIMITS.fullmatch(limits):
        raise ValueError("Invalid sponsor limits")
    return limits


def _parse_limits(text):
    match = LIMITS.fullmatch(text or "")
    if not match:
        raise ValueError("Invalid policy limits")
    access, *limits = match.groups()
    user, project, intro = map(parse_intro_limit, limits)
    return dict(access=access, user_limit=user, project_limit=project, intro_limit=intro)


def render(request_id, created_at, settings):
    """Bind the observation to the original owner request, even if the job queued."""
    if type(request_id) is not int or not 0 < request_id < 10**20 or not re.fullmatch(STAMP, created_at):
        raise ValueError("Invalid policy request")
    return (f"<!-- hack-af-policy:v1 {request_id} -->\n"
            f"Run on Harbor · open · {created_at}\n{_limits(settings)}")


def render_auto(run_id, created_at, settings):
    """An independent Actions snapshot. Use the run's creation time, never the posting time."""
    if type(run_id) is not int or not 0 < run_id < 10**20 or not re.fullmatch(STAMP, created_at):
        raise ValueError("Invalid policy run")
    prefix = f"<!-- hack-af-policy:v2 {run_id} -->\nSponsor policy · "
    if settings is None:
        return prefix + f"paused · {created_at}"
    return prefix + f"open · {created_at}\n{_limits(settings)}"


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


def latest(api, thread, owner_id, now):
    """Finish scanning every page before deciding which policy applies."""
    directive = automatic = None
    replies = []
    paused_request, notice = 0, None
    # GitHub lists issue comments in ascending ID order. Include yesterday's
    # policy across midnight, independently of the daily reservation window.
    for row in comments(api, thread + "/comments", since=now - MAX_AGE):
        author = row.get("user") or {}
        body = row.get("body") or ""
        if (body in (REFRESH, PAUSE) and author.get("type") == "User"
                and author.get("id") == owner_id):
            directive, automatic = row, None
            replies.clear()
        elif actions_bot(author):
            body = body.replace("\r\n", "\n")
            marker = RUN_MARKER.fullmatch(body.partition("\n")[0])
            if marker and body == paused_reply(marker[2], marker[1]) and int(marker[2]) > paused_request:
                paused_request, notice = int(marker[2]), row
            elif body.startswith("<!-- hack-af-policy:v2"):
                automatic = row
            elif directive and body.startswith(f"<!-- hack-af-policy:v1 {directive['id']} -->"):
                replies.append(row)
    # Ignore delayed declines for requests predating an owner refresh or a
    # previously published automatic snapshot. A queued snapshot may itself
    # predate the decline, so compare its observation time below.
    if notice and (not directive or paused_request > directive["id"]):
        if paused_request >= notice["id"]:
            raise ValueError("Invalid pause notice")
        if not automatic or paused_request > automatic["id"] or notice["id"] < automatic["id"]:
            return directive, replies, automatic, notice
    return directive, replies, automatic, None


def _meta(stamp, now):
    age = now - datetime.fromisoformat(stamp)
    if not timedelta(0) <= age < MAX_AGE:
        raise ValueError("Expired or future sponsor policy")
    return dict(as_of=stamp, age_seconds=int(age.total_seconds()))


def parse_auto(row, thread, now):
    posted = _check(row, "https://api.github.com/" + thread)
    match = AUTO.fullmatch(row["body"].replace("\r\n", "\n"))
    if not match or not datetime.fromisoformat(match[3]) <= posted <= now:
        raise ValueError("Unverified automatic policy")
    _, status, stamp, limits = match.groups()
    if status == "paused" and limits is not None:
        raise ValueError("Unexpected limits during pause")
    fields = _parse_limits(limits) if status == "open" else {}
    return dict(**_meta(stamp, now), status=status, **fields)


def read(api, thread, owner_id, now):
    directive, replies, automatic, notice = latest(api, thread, owner_id, now)
    url = "https://api.github.com/" + thread
    source = url.replace("api.github.com/repos/", "github.com/") + "#issuecomment-"
    if directive:
        created = _check(directive, url)
        if directive["body"] == PAUSE and now - created < MAX_AGE:
            return dict(**_meta(directive["created_at"], now), source=source + str(directive["id"]),
                        status="paused")
    # A delayed publication cannot supersede a newer owner request, even in the same second.
    snapshot = parse_auto(automatic, thread, now) if automatic else None
    if notice and (not snapshot or notice["created_at"] >= snapshot["as_of"]):
        _check(notice, url)
        return dict(**_meta(notice["created_at"], now), source=source + str(notice["id"]), status="paused")
    if snapshot and (not directive or snapshot["as_of"] > directive["created_at"]):
        return dict(**snapshot, source=source + str(automatic["id"]))
    if not directive:
        raise ValueError("No current sponsor policy")
    meta = _meta(directive["created_at"], now)
    if len(replies) != 1:
        raise ValueError("Expected one current policy reply")
    reply = replies[0]
    if not created <= _check(reply, url) <= now or reply["id"] <= directive["id"]:
        raise ValueError("No current policy reply")
    body = reply["body"].replace("\r\n", "\n")
    if body == paused_policy(directive["id"], directive["created_at"]):
        return dict(**meta, source=source + str(reply["id"]), status="paused")
    fields = _parse_limits(body.rsplit("\n", 1)[-1])
    settings = (fields["access"] == "restricted", fields["user_limit"],
                fields["project_limit"], fields["intro_limit"])
    # An unexpired reply from before the rename still carries the old heading.
    expected = render(directive["id"], directive["created_at"], settings)
    if body not in (expected, expected.replace("Run on Harbor · open", "Hack-AF quick · open", 1)):
        raise ValueError("Policy reply does not match the refresh")
    return dict(**meta, source=source + str(reply["id"]), status="open", **fields)
