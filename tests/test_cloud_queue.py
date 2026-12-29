"""Replay real queue messages against an in-memory, paginated #32."""
from collections import Counter
import unittest
from urllib.parse import parse_qs

from tools.cloud_queue import Declined, PATH, Queue, THREAD, limits


BOT = dict(type="Bot", login="github-actions[bot]", id=41898282)
STAMP = "2026-01-01T00:00:00Z"
READY = "Validation passed.\n<!-- hack-af-ready:v1 -->"


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.queue = Queue(self)

    def api(self, path, data=None):
        endpoint, _, query = path.partition("?")
        self.assertEqual(endpoint, PATH)
        if data is None:
            start = (int(parse_qs(query)["page"][0]) - 1) * 100
            return self.rows[start:start + 100]
        row = dict(id=1000 + len(self.rows), user=BOT, body=data["body"], created_at=STAMP,
                   updated_at=STAMP, issue_url="https://api.github.com/" + THREAD)
        self.rows.append(row)
        return row

    def submit(self, uid, *, ready=True, tier="quick"):
        request = self.api(PATH, {"body": "candidate"})
        request["user"] = dict(type="User", id=uid)
        cid = request["id"]
        self.queue.record(request)
        self.queue.enqueue(request, run=cid + 10000, tier=tier)
        if ready:
            self.queue.status(cid, "queued", READY)
        return cid

    def grant(self, project, user):
        item = self.queue.next(project, user)
        self.assertIsNotNone(item)
        self.queue.reserve(item, f"{item.cid:040x}", run=20000 + item.cid)
        return item.cid

    def test_both_variables_are_required_and_independent(self):
        env = dict(HACK_AF_PROJECT_CONCURRENCY="17", HACK_AF_USER_CONCURRENCY="3")
        self.assertEqual(limits(env), (17, 3))
        self.assertEqual(limits(dict(env, HACK_AF_PROJECT_CONCURRENCY="2")), (2, 3))
        self.assertEqual(limits(dict(env, HACK_AF_USER_CONCURRENCY="6")), (17, 6))
        for key in env:
            other = env.copy()
            del other[key]
            with self.assertRaisesRegex(Declined, key):
                limits(other)
            for value in ("", "0", "-1", "02", "+2", " 2", "2\n", "unlimited", "9" * 21):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(Declined, key):
                    limits({**env, key: value})

    def test_two_slots_go_to_different_users_until_first_request_finishes(self):
        a1, a2, b1 = (self.submit(uid) for uid in (11, 11, 22))
        self.assertEqual([self.grant(2, 1), self.grant(2, 1)], [a1, b1])
        self.queue.status(a1, "running", "Started.")
        self.queue.status(a1, "running", "Checking Harbor.")
        self.queue.status(b1, "cancelled", "Cancelled.")
        self.queue = Queue(self)
        self.assertEqual(self.queue.active, Counter({11: 1}))
        self.assertTrue(self.queue.tickets[a1].running)
        self.assertIsNone(self.queue.next(2, 1))
        self.queue.status(a1, "completed", "Done.")
        self.assertEqual(self.grant(2, 1), a2)

    def test_single_slot_rotates_after_late_arrival_and_preserves_fifo(self):
        a1 = self.submit(11)
        self.assertEqual(self.grant(1, 1), a1)
        a2, a3, b1 = (self.submit(uid) for uid in (11, 11, 22))
        self.assertIsNone(self.queue.next(1, 1))
        self.queue.status(a1, "completed", "Done.")
        for cid in (b1, a2, a3):
            self.queue = Queue(self)
            self.assertEqual(self.grant(1, 1), cid)
            self.queue.status(cid, "completed", "Done.")
        replay = Queue(self)
        self.assertEqual(replay.seen, {a1, a2, a3, b1})
        self.assertFalse(replay.tickets)
        self.assertEqual(replay.active.total(), 0)

    def test_slow_validation_blocks_only_the_same_contributor(self):
        a1 = self.submit(11, ready=False)
        a2, b1 = self.submit(11), self.submit(22)
        self.assertEqual(self.grant(3, 2), b1)
        self.assertIsNone(self.queue.next(3, 2))
        self.queue.status(a1, "declined", "Stale.")
        self.assertEqual(self.grant(3, 2), a2)

    def test_burst_replay_and_limit_changes_count_unfinished_grants(self):
        for uid in (11, 22, 33) * 20:
            self.submit(uid)
        grants = [self.grant(5, 2) for _ in range(5)]
        self.assertGreater(len(self.rows), 100)
        self.queue = Queue(self)
        self.assertEqual(self.queue.active, Counter({11: 2, 22: 2, 33: 1}))
        self.assertIsNone(self.queue.next(5, 2))
        self.assertIsNone(self.queue.next(2, 3))
        grants.append(self.grant(10, 2))
        self.assertIsNone(self.queue.next(10, 2))
        self.assertEqual(len(set(grants)), 6)
        self.assertEqual(self.queue.next(10, 3).uid, 11)

    def test_forged_replies_cannot_release_a_slot(self):
        cid = self.submit(11)
        self.grant(1, 1)
        for changes in (dict(type="User"), dict(id=13), dict(login="other[bot]")):
            fake = self.api(PATH, {"body": f"<!-- hack-af-quick:{cid} -->\nHack-AF quick · completed"})
            fake["user"] = {**BOT, **changes}
        self.assertEqual(Queue(self).active.total(), 1)

    def test_future_tiers_spend_the_same_project_and_contributor_capacity(self):
        other = self.submit(11, tier="full")
        item = self.queue.next(2, 1, tier="full")
        self.queue.reserve(item, "a" * 40, run=888)
        self.queue.status(other, "running", "Hosted.")
        own, peer = self.submit(11), self.submit(22)
        self.queue = Queue(self)
        self.assertIsNone(self.queue.next(1, 1))
        self.assertEqual(self.grant(2, 1), peer)
        self.assertIsNone(self.queue.next(3, 1))
        self.queue.status(other, "completed", "Done.")
        self.assertEqual(self.grant(2, 1), own)

    def test_inconsistent_actions_receipts_stop_replay(self):
        self.submit(11)
        self.grant(1, 1)
        slot = self.rows[-1]
        for changes in (dict(updated_at="2026-01-01T00:00:01Z"), dict(issue_url=slot["issue_url"] + "9"),
                        dict(body=slot["body"].splitlines()[0]), dict(id=self.rows[-2]["id"]),
                        dict(body=slot["body"][:25]),
                        dict(body=slot["body"].replace(" 11 ", " 22 "))):
            self.rows[-1] = {**slot, **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Queue(self)
        self.rows[-1] = slot
        ready = self.rows.pop(-2)
        with self.assertRaises(ValueError):
            Queue(self)
        self.rows.insert(-1, ready)
        self.api(PATH, {"body": slot["body"]})
        with self.assertRaises(ValueError):
            Queue(self)

    def test_closed_request_cannot_be_enqueued_again_on_replay(self):
        cid = self.submit(11)
        self.queue.status(cid, "cancelled", "Cancelled.")
        self.api(PATH, {"body": self.rows[1]["body"]})
        with self.assertRaises(ValueError):
            Queue(self)
