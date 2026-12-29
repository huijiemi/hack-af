"""Read the sponsor issue ledger. Only the serialized workflow may reserve a run."""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from urllib.parse import urlencode

from tools import attempts, pr_credit

PROJECT_LIMIT = 6
PERSON_LIMIT = 5
BOT_ID = 41898282
SLOT = re.compile(r"<!-- hack-af-slot:v1 ([1-9][0-9]{0,19}) ([1-9][0-9]{0,19}) ([a-f0-9]{40}) -->")


class Declined(ValueError):
    """Only fixed project messages may enter a comment."""


def allowance(uid, public):
    """Return the UTC daily limit, or None for a single introductory reservation."""
    if not public:
        return PERSON_LIMIT
    # The workflow reads only digest-pinned records from its trusted dev checkout.
    rows = attempts.reviewed()
    count = sum(row["author_id"] == uid for row in rows + pr_credit.reviewed(rows))
    return min(1 + count, PERSON_LIMIT) if count else None


def reservations(api, path, midnight, *, lifetime=False):
    # An introductory run needs the whole ledger, including earlier UTC days.
    query = {"per_page": 100}
    if not lifetime:
        query["since"] = (midnight - timedelta(seconds=1)).isoformat()
    for page in range(1, 101 if lifetime else 11):
        rows = api.api(path + "?" + urlencode(dict(query, page=page)))
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Incomplete quota ledger")
        for row in rows:
            author = row.get("user") or {}
            if (author.get("id") != BOT_ID or author.get("login") != "github-actions[bot]"
                    or author.get("type") != "Bot"):
                continue
            match = SLOT.fullmatch(row["body"].splitlines()[0]) if row.get("body") else None
            if match:
                today = datetime.fromisoformat(row["created_at"]) >= midnight
                if lifetime or today:
                    yield today, *match.groups()
        if len(rows) < 100:
            return
    raise Declined("Too many comments to check the sponsored limit safely.")


def availability(api, path, now, uid, *, public, cid=None, head=None):
    if type(uid) is not int or not 0 < uid < 10**20:
        raise ValueError("Invalid GitHub user ID")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    daily = allowance(uid, public)
    project = personal = 0
    for today, request, actor, candidate in reservations(api, path, midnight, lifetime=daily is None):
        if today:
            if request == str(cid) or candidate == head:
                raise Declined("This request or candidate already has a reservation today. Check the earlier result.")
            project += 1
        if actor == str(uid):
            personal += 1
    left = max(0, (daily or 1) - personal)
    pool = max(0, PROJECT_LIMIT - project)
    reason = None
    if not left and daily is None:
        reason = ("The one-time introductory run has been used. Keep your candidate commit. "
                  "A reviewed contribution unlocks a daily allowance.")
    elif not left or not pool:
        reason = ("The sponsored daily limit has been reached. Keep your candidate commit "
                  "and check again after midnight UTC.")
    return dict(period="once" if daily is None else "utc_day", limit=daily or 1,
                personal_remaining=left, project_remaining=pool, available=min(left, pool), reason=reason)
