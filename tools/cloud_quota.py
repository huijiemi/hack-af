"""Read the sponsor issue ledger. Only the serialized workflow may reserve a run."""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from urllib.parse import urlencode

from tools import attempts, pr_credit

BOT_ID = 41898282
SLOT = re.compile(r"<!-- hack-af-slot:v1 ([1-9][0-9]{0,19}) ([1-9][0-9]{0,19}) ([a-f0-9]{40}) -->")


class Declined(ValueError):
    """Only fixed project messages may enter a comment."""


def allowance(uid, public, user_limit):
    """Return (introductory, limit). Only a public newcomer has a lifetime limit."""
    if not public:
        return False, user_limit
    # The workflow reads only digest-pinned records from its trusted dev checkout.
    rows = attempts.reviewed()
    count = sum(row["author_id"] == uid for row in rows + pr_credit.reviewed(rows))
    if not count:
        return True, 1
    return False, min(1 + count, user_limit) if user_limit is not None else None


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


def availability(api, path, now, uid, *, public, cid=None, head=None,
                 user_limit=None, project_limit=None):
    if type(uid) is not int or not 0 < uid < 10**20:
        raise ValueError("Invalid GitHub user ID")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    introductory, limit = allowance(uid, public, user_limit)
    project = personal = 0
    # Always scan for duplicates, even if neither daily limit is enabled.
    for today, request, actor, candidate in reservations(api, path, midnight, lifetime=introductory):
        if today:
            if request == str(cid) or candidate == head:
                raise Declined("This request or candidate already has a reservation today. Check the earlier result.")
            project += 1
        if actor == str(uid):
            personal += 1
    left = max(0, limit - personal) if limit is not None else None
    pool = max(0, project_limit - project) if project_limit is not None else None
    remaining = min((n for n in (left, pool) if n is not None), default=None)
    reason = None
    if left == 0 and introductory:
        reason = ("The one-time introductory run has been used. Keep your candidate commit. "
                  "A reviewed contribution unlocks further runs.")
    elif remaining == 0:
        scope = "project" if pool == 0 else "user"
        reason = (f"The sponsored {scope} daily limit has been reached. Keep your candidate commit "
                  "and check again after midnight UTC.")
    return dict(period="once" if introductory else "utc_day", limit=limit,
                personal_remaining=left, project_remaining=pool, available=remaining,
                unlimited=remaining is None, reason=reason)


def can_reserve(budget):
    """An unknown estimate must never be mistaken for unlimited capacity."""
    available = budget["available"]
    if available is None:
        return budget.get("unlimited") is True
    return type(available) is int and available > 0
