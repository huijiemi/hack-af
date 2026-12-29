"""Replay the sponsored queue from #32. Only the serialized dispatcher grants slots."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import re

from tools.cloud_client import FINAL, ISSUES, SPONSOR_ISSUE, status_command, status_state
from tools.cloud_quota import Declined, SLOT, actions_bot, comments

THREAD = f"{ISSUES}/{SPONSOR_ISSUE}"
PATH = THREAD + "/comments"
ID = r"([1-9][0-9]{0,19})"
SPONSORED = ("quick", "full")
TIER = r"[a-z][a-z0-9-]{0,31}"
STATUS = re.compile(rf"<!-- hack-af-({TIER}):{ID} -->")
ENTRY = re.compile(rf"<!-- hack-af-queue:v1 {ID} {ID} ([0-9a-f]{{64}}) -->")
DISPATCH = re.compile(rf"<!-- hack-af-dispatch:v1 {ID} -->")


def limits(env):
    values = []
    for key in ("HACK_AF_PROJECT_CONCURRENCY", "HACK_AF_USER_CONCURRENCY"):
        raw = env.get(key, "")
        if not re.fullmatch(ID, raw):
            raise Declined(f"Set {key} to a positive integer without leading zeros in Actions variables.")
        values.append(int(raw))
    return tuple(values)


def fingerprint(comment):
    # Edits (even within a single timestamp tick) must not change a queued request.
    return sha256(comment["body"].encode("utf-8")).hexdigest()


@dataclass
class Ticket:
    cid: int
    uid: int
    source: int
    digest: str
    tier: str
    ready: bool = False
    run: int | None = None
    running: bool = False


def _check(ok):
    if not ok:
        raise ValueError("Incomplete or inconsistent sponsor queue")


class Queue:
    def __init__(self, api):
        self.api = api
        self.rows = []
        self.tickets = {}
        self.seen = set()
        self.active = Counter()
        self.rotation = []
        self.last_served = None
        for row in comments(api, PATH):
            self.record(row)

    def record(self, row):
        _check(not self.rows or row["id"] > self.rows[-1]["id"])
        self.rows.append(row)
        if not actions_bot(row.get("user") or {}):
            return
        lines = (row.get("body") or "").splitlines()
        if not lines:
            return
        status, slot = STATUS.fullmatch(lines[0]), SLOT.fullmatch(lines[0])
        if not (status or slot):
            _check(not lines[0].startswith(("<!-- hack-af-quick:", "<!-- hack-af-full:", "<!-- hack-af-slot:")))
            return
        _check(row["issue_url"] == "https://api.github.com/" + THREAD
               and row["created_at"] == row["updated_at"])
        cid = int(status[2] if status else slot[1])
        _check(cid < row["id"])
        item = self.tickets.get(cid)
        known = cid in self.seen
        self.seen.add(cid)
        if slot:
            offset = 2 if len(lines) > 1 and lines[1].startswith("<!-- hack-af-tier:") else 1
            claim = DISPATCH.fullmatch(lines[offset]) if len(lines) > offset else None
            if not claim:  # Historical quick reservations still consume daily/lifetime quota.
                _check(item is None)
                return
            _check(item and item.ready and item.run is None and item.uid == int(slot[2]))
            _check((item.tier == "quick" and offset == 1)
                   or (offset == 2 and lines[1] == f"<!-- hack-af-tier:{item.tier} -->"))
            item.run = int(claim[1])
            self.active[item.uid] += 1
            # A grant, not a completion or a poll, moves the cursor.
            self.rotation.remove(item.uid)
            self.rotation.append(item.uid)
            self.last_served = item.uid
            return
        tier = status[1]
        if tier not in SPONSORED and not item and (len(lines) < 2 or not ENTRY.fullmatch(lines[-1])):
            return  # Older, unrelated bot messages do not participate in this queue.
        _check(not item or item.tier == tier)
        state = status_state(lines[1], tier) if len(lines) > 1 else None
        _check(state)
        if state in FINAL:
            if item and item.run:
                self.active[item.uid] -= 1
            self.tickets.pop(cid, None)
        elif state == "running":
            _check(item and item.run)
            item.running = True
        elif not item:
            entry = ENTRY.fullmatch(lines[-1])
            _check(entry and not known)
            uid, source, digest = entry.groups()
            self.tickets[cid] = Ticket(cid, int(uid), int(source), digest, tier)
            if int(uid) not in self.rotation:
                # Give new arrivals a turn before the most recently served user.
                position = -1 if self.last_served is not None else len(self.rotation)
                self.rotation.insert(position, int(uid))
        else:
            _check(item.run is None and lines[-1] == "<!-- hack-af-ready:v1 -->")
            item.ready = True

    def post(self, body):
        row = self.api.api(PATH, {"body": body})
        _check(actions_bot(row["user"]) and row["body"] == body)
        self.record(row)

    def status(self, cid, state, detail, *, tier="quick"):
        if cid in self.tickets:
            tier = self.tickets[cid].tier
        _check(re.fullmatch(TIER, tier))
        # In-flight workers replay these exact headings, including the tier.
        self.post(f"<!-- hack-af-{tier}:{cid} -->\nHack-AF {tier} · {state}\n\n{detail}")

    def enqueue(self, comment, run, *, tier="quick"):
        cid, uid = comment["id"], comment["user"]["id"]
        marker = f"<!-- hack-af-queue:v1 {uid} {run} {fingerprint(comment)} -->"
        self.status(cid, "queued", f"Request {cid} is waiting for validation and a free slot.\n{marker}", tier=tier)

    def reserve(self, item, head, run):
        # One comment is both the quota debit and the durable exclusive grant.
        marker = "" if item.tier == "quick" else f"<!-- hack-af-tier:{item.tier} -->\n"
        self.post(f"<!-- hack-af-slot:v1 {item.cid} {item.uid} {head} -->\n"
                  f"{marker}<!-- hack-af-dispatch:v1 {run} -->\n"
                  f"Run on Harbor · Reserved one sponsored {item.tier} run for request {item.cid}.\n\n"
                  f"Track it with `{status_command(item.cid, item.tier)}`.")

    def next(self, project, user):
        if self.active.total() >= project:
            return None
        first = {}
        for item in sorted(self.tickets.values(), key=lambda ticket: ticket.cid):
            if item.run is None:
                first.setdefault(item.uid, item)
        for uid in self.rotation:
            if uid in first and first[uid].tier in SPONSORED and first[uid].ready and self.active[uid] < user:
                return first[uid]
        return None
