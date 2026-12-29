"""Offline Git and synthetic GitHub checks for Run on Harbor."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import cloud_client as cloud, cloud_policy, cloud_quota, contribute


BASE, HEAD = "a" * 40, "b" * 40
BODY = f"/hack-af quick alex/hack-af rules/turn {BASE} {HEAD}"
FULL = BODY.replace("quick", "full")
ISSUE = f"{cloud.ISSUES}/32"
URL = f"https://api.github.com/{ISSUE}"
BOT = {"type": "Bot", "login": "github-actions[bot]", "id": 41898282}
USER = {"type": "User", "login": "alex"}
SUBMIT = ["submit", "--issue", "32", "--confirm"]
STATUS = ["status", "--issue", "32", "--request", "500"]


def comment(number=500, body=BODY, user=USER):
    return {"id": number, "body": body, "issue_url": URL, "user": user,
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}


def result(state="completed", number=600, *, tier="quick"):
    count = 12 if tier == "quick" else 1000
    return comment(number, f"<!-- hack-af-{tier}:500 -->\nHack-AF {tier} · {state}\n{count} pairs", BOT)


def reference(branch, sha):
    return {"ref": f"refs/heads/{branch}", "object": {"type": "commit", "sha": sha}}


class ClientTests(unittest.TestCase):
    def run_cli(self, *args):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            code = cloud.main(list(args))
        return code, out.getvalue() + err.getvalue()

    def test_grammar_rejects_ambiguous_refs_and_multiline_comments(self):
        for tier, body in (("quick", BODY), ("full", FULL)):
            self.assertEqual(cloud.parse_request(body), ("alex/hack-af", "rules/turn", BASE, HEAD, tier))
        for name in ("dev", "main", "a..b", "p/.z", "foo.lock/b", "foo./b", "a/", "a//b",
                     "a%2Fb", "a@{b", "-branch", "a&b", "a\nb", "b" * 129, "例子"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                cloud.parse_request(BODY.replace("rules/turn", name))
        for invalid in (None, BODY + "\n", "\t" + BODY, BODY + "\r\n" + FULL, BODY.replace(HEAD, BASE),
                        FULL + " public-credit", BODY + " public-credit public-credit", BODY + " archive-code ",
                        FULL + "\n", FULL.replace("full", "FULL"), BODY.replace("quick", "blind"),
                        BODY.replace("alex", "github.com/other"), BODY.replace("alex", "a" * 40),
                        BODY.replace("alex", "-a"), BODY.replace(BASE, "0" * 40), BODY.replace(HEAD, "ABC")):
            with self.assertRaises(ValueError):
                cloud.parse_request(invalid)

    def test_plan_in_a_real_fork_is_offline_and_uses_official_dev(self):
        with TemporaryDirectory(prefix="cloud test ") as work, patch.object(cloud, "ROOT", Path(work)), \
                patch.object(cloud, "GitHub") as auth:
            def git(*cmd):
                env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
                env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
                return subprocess.check_output(["git", "-C", work, "-c", "user.name=test",
                                                "-c", "user.email=test@example.invalid",
                                                "-c", "commit.gpgSign=false", *cmd], env=env).decode().strip()
            git("init", "-q", "-b", "rules/turn", "--template=")
            git("remote", "add", "origin", "git@github.com:alex/hack-af.git")
            git("remote", "add", "upstream", "https://github.com/zhoubay/hack-af.git")
            folder = Path(work, "submission")
            folder.mkdir()
            (folder / "RULES.md").write_text("example")
            predictor = folder / "predict.py"
            predictor.write_text("raise SystemExit")
            git("add", "submission")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/upstream/dev", base)
            predictor.write_text("raise SystemExit(1)")
            git("commit", "-qam", "new")
            head = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/dev", head)
            code, output = self.run_cli("plan")
            self.assertEqual(code, 0, output)
            self.assertIn("https://github.com/zhoubay/hack-af/issues/32", output)
            self.assertIn(f"/hack-af quick alex/hack-af rules/turn {base} {head}", output.splitlines())
            self.assertIn("hack-af harbor quota", output)
            self.assertIn("hack-af harbor submit --confirm", output)
            self.assertIn("Harbor credits", output)
            self.assertIn("neither optional permission", output)
            for options in (["public-credit"], ["archive-code"], ["public-credit", "archive-code"]):
                code, output = self.run_cli("plan", *("--" + option for option in options))
                self.assertEqual(code, 0, output)
                self.assertIn(f"/hack-af quick alex/hack-af rules/turn {base} {head} " + " ".join(options),
                              output.splitlines())
                self.assertIn("code change fingerprints", output)
            self.assertEqual(self.run_cli("plan", "--tier", "full", "--archive-code")[0], 1)
            code, output = self.run_cli("plan", "--tier", "full")
            self.assertEqual(code, 0, output)
            self.assertIn(f"/hack-af full alex/hack-af rules/turn {base} {head}", output.splitlines())
            self.assertIn("hack-af harbor submit --tier full --confirm", output)
            self.assertIn("check #32 for full availability", output)
            self.assertIn("each use one shared slot", output)
            git("remote", "set-url", "upstream", "https://github.com.example/zhoubay/hack-af")
            self.assertEqual(self.run_cli("plan", "--issue", "32")[0], 1)
            self.assertEqual(self.run_cli("plan", "--issue", "32", "--base", base)[0], 0)
            auth.assert_not_called()

    def test_wrong_issue_never_posts_even_with_confirmation(self):
        with patch.object(cloud, "GitHub") as auth, self.assertRaises(SystemExit):
            self.run_cli("submit", "--issue", "15", "--confirm")
        auth.assert_not_called()
        client = Mock()
        with self.assertRaises(ValueError):
            cloud.submit(client, 15, BODY)
        client.api.assert_not_called()

    @staticmethod
    def policy(settings=("", 20, 1000, 5), number=100, stamp="2025-12-31T23:59:00Z"):
        request = comment(number, cloud_policy.REFRESH, dict(USER, login="zhoubay", id=8))
        request.update(created_at=stamp, updated_at=stamp)
        return [request, comment(number + 1, cloud_policy.render(number, stamp, settings), BOT)]

    def check_quota(self, rows, *, account=27, private=False, locked=False, legacy=()):
        project = dict(full_name=cloud.PROJECT, private=private, owner={"id": 8})
        issue = dict(self.responses()[ISSUE], locked=locked, body="Old announcement: six runs per day.")

        def get(path):
            if path.startswith(ISSUE + "/comments?"):
                start = (int(path.split("page=")[-1]) - 1) * 100
                return rows[start:start + 100]
            return {"user": dict(USER, id=account), "repos/" + cloud.PROJECT: project, ISSUE: issue}[path]

        def probe(*args):
            return {"upstream": "https://github.com/" + cloud.PROJECT, "--is-shallow-repository": "false",
                    "refs/remotes/upstream/dev": BASE}[args[-1]]

        with patch.object(cloud, "GitHub") as auth, patch.object(cloud, "datetime") as clock, \
                patch.object(cloud, "_git", side_effect=AssertionError), \
                patch.object(contribute.doctor, "probe", side_effect=probe), \
                patch.object(contribute.doctor, "trial_gap", return_value="No Docker"), \
                patch.object(contribute, "refresh", side_effect=AssertionError), \
                patch.object(contribute, "launch", side_effect=AssertionError):
            clock.now.return_value = datetime.fromisoformat("2026-01-01T00:01:00Z")
            auth.return_value.api.side_effect = get
            code, output = self.run_cli("quota", *legacy)
            budget = json.loads(output)
            self.assertEqual(budget["checked_at"], "2026-01-01T00:01:00Z")
            args = contribute.options().parse_args(["plan", "--level", "auto", "--online", *legacy])
            plan = contribute.dispatch(args)
            self.assertEqual(plan["sponsor_quota"], budget)
            self.assertEqual(code, int(budget["status"] == "unknown"))
            self.assertEqual(plan["status"], "cloud_quick" if cloud_quota.can_reserve(budget) else "cloud_deferred")
            self.assertTrue(budget["advisory"])
            self.assertNotIn(HEAD, output)
            self.assertTrue(all(len(c.args) == 1 for c in auth.return_value.api.call_args_list))
        return budget

    def test_rename_preserves_existing_policy_replies_and_rejects_unknown_headings(self):
        request, reply = self.policy()
        self.assertIn("Run on Harbor · open", reply["body"])
        old = dict(reply, body=reply["body"].replace("Run on Harbor", "Hack-AF quick"))
        self.assertEqual(self.check_quota([request, old]), self.check_quota([request, reply]))
        other = dict(reply, body=reply["body"].replace("Run on Harbor", "Other"))
        self.assertEqual(self.check_quota([request, other])["status"], "unknown")

    def test_six_reservations_show_usage_only_and_limits_come_from_current_policy(self):
        slots = [comment(i + 200, f"<!-- hack-af-slot:v1 {i} 99 {i:040x} -->", BOT) for i in range(1, 7)]
        for cap, left, available in ((1000, 994, 5), (6, 0, 0), (None, None, 5)):
            rows = self.policy(("", 20, cap, 5)) + slots
            budget = self.check_quota(rows, legacy=("--intro-limit", "1"))
            self.assertEqual(budget["status"], "open")
            self.assertEqual(budget["source"], "https://github.com/zhoubay/hack-af/issues/32#issuecomment-101")
            self.assertEqual((budget["as_of"], budget["age_seconds"]), (rows[0]["created_at"], 120))
            self.assertEqual((budget["user_daily_remaining"], budget["personal_remaining"]), (20, 5))
            self.assertEqual((budget["project_daily_used"], budget["project_daily_limit"]), (6, cap))
            self.assertEqual((budget["project_remaining"], budget["available"]), (left, available))
            self.assertEqual(budget["project_unlimited"], cap is None)
            self.assertFalse(budget["unlimited"])

    def test_quick_and_full_share_one_balance_and_results_do_not_spend_slots(self):
        quick = comment(110, f"<!-- hack-af-slot:v1 109 27 {HEAD} -->\nReserved.", BOT)
        full = comment(112, f"<!-- hack-af-slot:v1 111 27 {HEAD} -->\n{cloud_quota.FULL_MARKER}\nReserved.", BOT)
        rows = self.policy() + [quick, full, result("completed", tier="full")]
        budget = self.check_quota(rows)
        self.assertEqual((budget["user_daily_used"], budget["project_daily_used"]), (2, 2))
        self.assertEqual((budget["user_daily_remaining"], budget["project_remaining"],
                          budget["lifetime_remaining"], budget["available"]), (18, 998, 3, 3))

    def test_lifetime_and_daily_balances_private_accounts_and_disabled_limits(self):
        old = comment(99, f"<!-- hack-af-slot:v1 98 27 {HEAD} -->\nReserved.", BOT)
        old["created_at"] = "2020-01-01T00:00:00Z"
        today = comment(110, f"<!-- hack-af-slot:v1 109 27 {BASE} -->", BOT)
        budget = self.check_quota([old] + self.policy() + [today])
        self.assertEqual((budget["user_daily_remaining"], budget["lifetime_remaining"],
                          budget["project_remaining"], budget["available"]), (19, 3, 999, 3))
        for private, account in ((True, 27), (False, 8)):
            budget = self.check_quota(self.policy(), private=private, account=account)
            self.assertEqual(budget["available"], 20)
            self.assertIsNone(budget["lifetime_remaining"])
        for intro, left in ((None, None), (0, 0), (1, 0), (5, 4)):
            budget = self.check_quota([old] + self.policy(("", None, None, intro)))
            self.assertEqual(budget["available"], left)
            self.assertEqual(budget["unlimited"], left is None)
        restricted = self.check_quota(self.policy(("123456789", 20, 1000, 5)))
        self.assertIsNone(restricted["available"])
        self.assertNotIn("123456789", str(restricted))

    def test_missing_stale_edited_forged_and_incomplete_policy_never_imply_capacity(self):
        request, reply = self.policy()
        cases = [[], [request], [reply], self.policy(stamp="2025-12-31T00:01:00Z"),
                 self.policy(stamp="2026-01-01T00:02:00Z"), [dict(request, user=dict(USER, id=27)), reply],
                 [request, reply, reply], [request, reply, self.policy(number=110)[0]]]
        for changes in (dict(user=dict(BOT, id=27)), dict(user=dict(BOT, type="User")),
                        dict(user=dict(BOT, login="other[bot]")), dict(issue_url=URL + "0"),
                        dict(updated_at="2026-01-01T00:00:01Z"), dict(id=99),
                        dict(body=reply["body"] + "\nunsolicited"),
                        dict(body=reply["body"].replace("1000", "0")),
                        dict(body=reply["body"].replace("v1 100", "v1 999"))):
            cases.append([request, dict(reply, **changes)])
        for index, rows in enumerate(cases):
            with self.subTest(index=index):
                budget = self.check_quota(rows, legacy=("--intro-limit", "unlimited"))
                self.assertEqual(budget["status"], "unknown")
                self.assertFalse(budget["unlimited"])
                self.assertFalse(cloud_quota.can_reserve(budget))
                for key in ("available", "personal_remaining", "project_remaining", "project_unlimited"):
                    self.assertIsNone(budget[key])
                self.assertNotIn("reached", budget["reason"])
        self.assertEqual(self.check_quota(self.policy(), locked=True)["status"], "unknown")

    def test_latest_owner_pause_and_refresh_across_pages_supersede_older_policy(self):
        rows = self.policy() + [comment()] * 98
        rows.append(comment(600, cloud_policy.PAUSE, rows[0]["user"]))
        paused = self.check_quota(rows)
        self.assertEqual(paused["status"], "paused")
        self.assertFalse(cloud_quota.can_reserve(paused))
        self.assertIsNone(paused["available"])
        rows.extend(self.policy(("", 2, 10, 5), number=610, stamp="2026-01-01T00:00:00Z"))
        self.assertEqual(self.check_quota(rows)["available"], 2)

    @staticmethod
    def auto_policy(number=600, stamp="2025-12-31T23:59:30Z", settings=("", 2, 10, 5)):
        return comment(number, cloud_policy.render_auto(1000 + number, stamp, settings), BOT)

    def test_automatic_policy_bootstraps_quota_and_online_plan_without_owner_comments(self):
        slot = comment(501, f"<!-- hack-af-slot:v1 500 27 {HEAD} -->", BOT)
        auto = self.auto_policy()
        rows = [comment(i) for i in range(1, 100)] + [slot, auto]
        budget = self.check_quota(rows)
        self.assertEqual(budget["status"], "open")
        self.assertEqual(budget["source"], "https://github.com/zhoubay/hack-af/issues/32#issuecomment-600")
        self.assertEqual((budget["as_of"], budget["age_seconds"]), ("2025-12-31T23:59:30Z", 90))
        self.assertEqual((budget["user_daily_remaining"], budget["project_remaining"],
                          budget["lifetime_remaining"], budget["available"]), (1, 9, 4, 1))
        restricted = self.check_quota([self.auto_policy(settings=("123456789", 2, 10, 5))])
        self.assertFalse(cloud_quota.can_reserve(restricted))
        self.assertNotIn("123456789", str(restricted))

    def test_invalid_automatic_policy_cannot_authorize_sharing(self):
        auto = self.auto_policy()
        body = auto["body"]
        cases = [dict(auto, user=USER), dict(auto, user=dict(BOT, id=27)),
                 dict(auto, user=dict(BOT, login="other[bot]")), dict(auto, issue_url=URL + "0"),
                 dict(auto, updated_at="2026-01-01T00:00:01Z"), dict(auto, body=body + "\nextra"),
                 dict(auto, body=body.replace("v2 1600", "v2 0")),
                 dict(auto, body=body.replace("Project/day 10", "Project/day 0")),
                 self.auto_policy(stamp="2025-12-31T00:01:00Z"),  # Run started exactly 24 hours ago.
                 self.auto_policy(stamp="2026-01-01T00:00:01Z"),  # Run started after its comment.
                 dict(auto, created_at="2026-01-01T00:02:00Z", updated_at="2026-01-01T00:02:00Z")]
        for index, row in enumerate(cases):
            with self.subTest(index=index):
                budget = self.check_quota([row])
                self.assertEqual(budget["status"], "unknown")
                self.assertFalse(cloud_quota.can_reserve(budget))
                self.assertIsNone(budget["available"])

    def test_automatic_refresh_respects_manual_pause_and_request_time(self):
        manual = self.policy()
        auto = self.auto_policy()
        self.assertEqual(self.check_quota(manual + [auto])["available"], 2)
        paused = self.auto_policy(601, "2026-01-01T00:00:00Z", None)
        self.assertEqual(self.check_quota([auto, paused])["status"], "paused")
        self.assertEqual(self.check_quota([auto, dict(paused, user=USER)])["available"], 2)
        pause = dict(manual[0], body=cloud_policy.PAUSE)
        self.assertEqual(self.check_quota([pause, auto])["status"], "paused")
        damaged = dict(auto, id=95, updated_at="2026-01-01T00:00:02Z")
        self.assertEqual(self.check_quota([damaged] + manual)["available"], 5)
        self.assertEqual(self.check_quota(manual + [manual[1], auto])["available"], 2)
        for stamp in ("2025-12-31T23:58:59Z", manual[0]["created_at"]):
            # A queued run may post later than the owner and the matching reply.
            delayed = self.auto_policy(stamp=stamp)
            self.assertEqual(self.check_quota([manual[0], delayed])["status"], "unknown")
            self.assertEqual(self.check_quota(manual + [delayed])["available"], 5)

    def test_pause_reply_suspends_sharing_until_a_newer_verified_refresh(self):
        notice = comment(501, cloud_policy.paused_reply(500), BOT)
        for rows in ([notice], self.policy() + [notice]):
            budget = self.check_quota(rows)
            self.assertEqual(budget["status"], "paused")
            self.assertTrue(budget["source"].endswith("#issuecomment-501"))
            self.assertEqual(budget["age_seconds"], 60)
            self.assertFalse(cloud_quota.can_reserve(budget))
        refresh, reply = self.policy(number=510, stamp="2026-01-01T00:00:00Z")
        self.assertEqual(self.check_quota([notice, refresh])["status"], "unknown")
        rows = [notice, refresh, reply, dict(notice, id=520, body=cloud_policy.paused_reply(505))]
        self.assertEqual(self.check_quota(rows)["status"], "open")
        self.assertEqual(self.check_quota([refresh, dict(reply, body=cloud_policy.paused_policy(
            510, refresh["created_at"]))])["status"], "paused")
        for changes in (dict(user=USER), dict(issue_url=URL + "0"), dict(id=499),
                        dict(updated_at="2026-01-01T00:00:01Z"),
                        dict(created_at="2025-12-31T00:01:00Z", updated_at="2025-12-31T00:01:00Z")):
            self.assertEqual(self.check_quota([dict(notice, **changes)])["status"], "unknown")
        self.assertEqual(self.check_quota(self.policy() + [dict(notice, user=USER)])["status"], "open")

    def test_auto_refresh_orders_pause_declines_by_request_and_observation(self):
        before = self.auto_policy(number=460)
        notice = comment(501, cloud_policy.paused_reply(500), BOT)
        queued = self.auto_policy(number=502)
        after = self.auto_policy(number=503, stamp="2026-01-01T00:00:01Z")
        after.update(created_at="2026-01-01T00:00:05Z", updated_at="2026-01-01T00:00:05Z")
        self.assertEqual(self.check_quota([before, notice])["status"], "paused")
        full_pause = dict(notice, body=cloud_policy.paused_reply(500, "full"))
        self.assertEqual(self.check_quota([before, full_pause])["status"], "paused")
        self.assertEqual(self.check_quota([before, full_pause, after])["status"], "open")
        self.assertEqual(self.check_quota([before, notice, queued])["status"], "paused")
        self.assertEqual(self.check_quota([before, notice, after])["status"], "open")
        late = dict(notice, id=504, created_at="2026-01-01T00:00:10Z", updated_at="2026-01-01T00:00:10Z")
        self.assertEqual(self.check_quota([after, late])["status"], "open")

    def test_confirmation_cannot_be_omitted_or_abbreviated(self):
        with patch.object(cloud, "GitHub") as auth:
            for args in (SUBMIT[:-1], SUBMIT[:-1] + ["--con"], SUBMIT + ["--intro-limit", "5"],
                         ["submit", "--tier", "full"], SUBMIT + ["--tier", "blind"],
                         ["quota", "--intro-limit", "01"], ["plan", "--issue", "1000000000"],
                         STATUS + ["--request", "9" * 21], STATUS + ["--timeout", "0"]):
                with self.assertRaises(SystemExit):
                    self.run_cli(*args)
            auth.assert_not_called()

    def responses(self):
        return {"user": USER,
                "repos/alex/hack-af": {"fork": True, "private": True, "full_name": "alex/hack-af",
                                       "parent": {"full_name": cloud.PROJECT}},
                ISSUE: {"number": 32, "url": URL, "locked": False, "state": "open"},
                "repos/alex/hack-af/git/ref/heads/rules/turn": reference("rules/turn", HEAD),
                f"repos/{cloud.PROJECT}/git/ref/heads/dev": reference("dev", BASE)}

    def test_only_one_post_to_the_official_issue_after_checks(self):
        for upstream in (True, False):
            repo = cloud.PROJECT if upstream else "alex/hack-af"
            body = BODY.replace("alex/hack-af", repo)
            calls = []
            responses = self.responses()
            responses[f"repos/{repo}/git/ref/heads/rules/turn"] = reference("rules/turn", HEAD)

            def api(path, data=None):
                if data is None:
                    return responses[path]
                calls.append((path, data))
                return comment(body=body)

            with patch.object(cloud, "GitHub") as github, patch.object(cloud, "plan", return_value=body):
                github.return_value.api.side_effect = api
                code, output = self.run_cli(*(SUBMIT if upstream else ["submit", "--confirm"]))
            self.assertEqual(code, 0, output)
            self.assertEqual(calls, [(ISSUE + "/comments", {"body": body})])
            self.assertIn("hack-af harbor status --issue 32 --request 500 --wait", output.splitlines())

    def test_submit_full_directly_without_a_pr_or_an_earlier_run(self):
        responses = self.responses()
        posts = []

        def api(path, data=None):
            if data is None:
                return responses[path]
            posts.append((path, data))
            return comment(body=FULL)

        with patch.object(cloud, "GitHub") as github, patch.object(cloud, "_git", return_value=HEAD), \
                patch("tools.cloud_task.validate") as validate:
            github.return_value.api.side_effect = api
            code, output = self.run_cli(*SUBMIT, "--tier", "full", "--repo", "alex/hack-af",
                                        "--branch", "rules/turn", "--base", BASE)
        self.assertEqual(code, 0, output)
        validate.assert_called_once_with(cloud.ROOT, BASE, HEAD)
        self.assertEqual(posts, [(ISSUE + "/comments", {"body": FULL})])
        self.assertIn("hack-af harbor status --issue 32 --request 500 --wait --timeout 3000", output.splitlines())

    def test_wrong_owner_fork_issue_or_moving_refs_never_post(self):
        for path, changes in (("user", {"login": "other"}),
                              ("repos/alex/hack-af", {"parent": {"full_name": "other/hack-af"}}),
                              (ISSUE, {"state": "closed"}), (ISSUE, {"pull_request": {}}),
                              (ISSUE, {"locked": True}), (ISSUE, {"url": "https://example.com"}),
                              ("repos/alex/hack-af/git/ref/heads/rules/turn", reference("rules/turn", BASE)),
                              (f"repos/{cloud.PROJECT}/git/ref/heads/dev", reference("dev", HEAD))):
            responses = self.responses()
            responses[path] = {**responses[path], **changes}
            client = Mock()
            client.api.side_effect = responses.__getitem__
            with self.subTest(path=path), self.assertRaises(ValueError), redirect_stdout(StringIO()):
                cloud.submit(client, 32, BODY)
            self.assertTrue(all(len(c.args) == 1 for c in client.api.call_args_list))

    def test_status_ignores_forged_and_misdirected_replies_across_pages(self):
        bad = {**result(), "body": result()["body"] + "\nforged"}
        page = [{**bad, "user": USER}, {**bad, "user": {**BOT, "type": "User"}},
                {**bad, "user": {**BOT, "id": 12345}},
                {**bad, "id": 499}, {**bad, "issue_url": URL + "9"},
                {**bad, "body": bad["body"].replace(":500", ":501")},
                {**bad, "body": bad["body"] + "\033[2J"}]
        page += [comment()] * (100 - len(page))
        with patch.object(cloud, "GitHub") as github:
            client = github.return_value
            client.api.side_effect = [comment(), page, [result()]]
            code, output = self.run_cli("status", "--request", "500")
            self.assertEqual(code, 0, output)
            self.assertIn("Run on Harbor · completed\n12 pairs", output)
            self.assertNotIn("forged", output)
            self.assertIn("page=2", client.api.call_args.args[0])
            self.assertIn("since=2025-12-31", client.api.call_args.args[0])

    def test_harbor_heading_without_a_tier_is_quick_only(self):
        reply = result()
        reply["body"] = reply["body"].replace("Hack-AF quick", "Run on Harbor")
        with patch.object(cloud, "GitHub") as github:
            github.return_value.api.side_effect = [comment(), [reply]]
            code, output = self.run_cli(*STATUS)
            self.assertEqual(code, 0, output)
            self.assertIn("Run on Harbor · completed", output)
        self.assertIsNone(cloud.status_state("Run on Harbor · completed", "full"))

    def test_status_rejects_an_unrelated_request_or_wrong_issue(self):
        for row in (comment(499), comment(body="other"), {**comment(), "issue_url": URL + "9"},
                    {**comment(), "updated_at": "2026-01-01T00:00:01Z"}):
            with patch.object(cloud, "GitHub") as github:
                github.return_value.api.return_value = row
                self.assertEqual(self.run_cli(*STATUS)[0], 1)
                self.assertEqual(github.return_value.api.call_count, 1)

    def test_status_reports_latest_trusted_progress_or_terminal_reply_across_pages(self):
        page = [result("queued", 501)] + [comment(i) for i in range(502, 601)]
        running = result("running", 601)
        forged = [dict(result(number=602), updated_at="2026-01-01T00:00:01Z"),
                  dict(result(number=603), user=USER), dict(result(number=604), issue_url=URL + "9")]
        for tail, state, number in ((forged, "queued", 501),
                                    ([running] + forged, "running", 601),
                                    ([running, result(number=602)], "completed", 602)):
            with self.subTest(state=state), patch.object(cloud, "GitHub") as github:
                github.return_value.api.side_effect = [comment(), page, tail]
                code, output = self.run_cli(*STATUS)
                self.assertEqual(code, 0, output)
                self.assertIn(f"Run on Harbor · {state}", output)
                self.assertEqual(output.count("Run on Harbor ·"), 1)
                self.assertIn(f"#issuecomment-{number}", output)
                self.assertNotIn("No matching result", output)

    def test_wait_reports_transitions_once_and_does_not_exit_on_progress(self):
        queue = [result("queued", 501)]
        active = queue + [result("running", 502)]
        recovery = active + [result("running", 503)]
        with patch.object(cloud, "GitHub") as github, patch.object(cloud.time, "sleep") as sleep:
            github.return_value.api.side_effect = [comment(), queue, queue, active, recovery, recovery + [result()]]
            code, output = self.run_cli(*STATUS, "--wait")
        self.assertEqual(code, 0, output)
        self.assertEqual(sleep.call_count, 4)
        self.assertEqual([line for line in output.splitlines() if line.startswith("Run on Harbor · ")],
                         ["Run on Harbor · queued", "Run on Harbor · running", "Run on Harbor · completed"])

    def test_quick_evidence_metadata_stays_out_of_human_status(self):
        reply = result()
        reply["body"] += "\n<!-- hack-af-quick-evidence:v1 metadata -->"
        with patch.object(cloud, "GitHub") as github:
            github.return_value.api.side_effect = [comment(), [reply]]
            code, output = self.run_cli(*STATUS)
        self.assertEqual(code, 0, output)
        self.assertIn("12 pairs", output)
        self.assertNotIn("metadata", output)

    def test_full_wait_follows_the_queue_across_pages_until_incomplete(self):
        page = [result("queued", 501, tier="full"), result("completed", 502)]
        page += [comment(i) for i in range(503, 601)]
        running = result("running", 601, tier="full")
        done = result("incomplete", 602, tier="full")
        with patch.object(cloud, "GitHub") as github, patch.object(cloud.time, "sleep") as sleep:
            github.return_value.api.side_effect = [
                comment(body=FULL), page, [], page, [running], page, [running, done]]
            code, output = self.run_cli(*STATUS, "--wait")
        self.assertEqual(code, 1, output)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual([line for line in output.splitlines() if line.startswith("Run on Harbor ")],
                         ["Run on Harbor · Full · queued", "Run on Harbor · Full · running", "Run on Harbor · Full · incomplete"])
        self.assertIn("#issuecomment-602", output)

    def test_status_uses_original_tier_for_both_marker_and_heading(self):
        wrong_heading = result()
        wrong_heading["body"] = wrong_heading["body"].replace("hack-af-quick:", "hack-af-full:")
        wrong_marker = result()
        wrong_marker["body"] = wrong_marker["body"].replace("Hack-AF quick", "Hack-AF full")
        with patch.object(cloud, "GitHub") as github:
            for state in ("completed", "incomplete", "declined", "failed", "cancelled"):
                github.return_value.api.side_effect = [
                    comment(body=FULL), [result(), wrong_heading, wrong_marker, result(state, tier="full")]]
                code, output = self.run_cli(*STATUS)
                self.assertEqual(code, int(state != "completed"), output)
                self.assertIn(f"Run on Harbor · Full · {state}", output)
                self.assertNotIn("12 pairs", output)

    def test_wait_and_terminal_failures(self):
        with patch.object(cloud, "GitHub") as github, patch.object(cloud.time, "sleep") as sleep:
            client = github.return_value
            for state in ("failed", "declined", "cancelled", "completed"):
                client.api.side_effect = [comment(), [], [result(state)]]
                code, output = self.run_cli(*STATUS, "--wait")
                self.assertEqual(code, int(state != "completed"), output)
                self.assertIn(f"Run on Harbor · {state}", output)
                if state == "declined":
                    self.assertIn(f"Keep rules/turn at {HEAD}", output)
            self.assertEqual(sleep.call_count, 4)
            client.api.side_effect = [comment(), [result("running")]]
            with patch.object(cloud.time, "monotonic", side_effect=[0, 5]):
                code, output = self.run_cli(*STATUS, "--wait", "--timeout", "1")
            self.assertEqual(code, 1)
            self.assertIn("running", output)
            self.assertIn("Timed out", output)

    def test_no_redirects_credentials_or_api_output_in_errors(self):
        with patch.dict(os.environ, {"GH_TOKEN": "SECRET"}), \
                patch.object(cloud.http.client, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 302
            code, output = self.run_cli(*STATUS)
            self.assertEqual(code, 1)
            self.assertIn("302", output)
            self.assertNotIn("SECRET", output)
            connection.assert_called_once_with("api.github.com", timeout=20)
            connection.return_value.request.assert_called_once()

    def test_gh_fallback_is_pinned_to_github_com_and_does_not_print_token(self):
        with patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_HOST": "example.com"}), \
                patch.object(cloud.subprocess, "check_output", return_value="SECRET\n") as gh, \
                patch.object(cloud.http.client, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 403
            code, output = self.run_cli(*STATUS)
            self.assertEqual(code, 1)
            self.assertNotIn("SECRET", output)
            self.assertEqual(gh.call_args.args[0], ["gh", "auth", "token", "--hostname", "github.com"])
            self.assertEqual(connection.call_args.args, ("api.github.com",))

    def test_launchers_offer_harbor_and_keep_cloud_as_an_unlisted_alias(self):
        windows = [sys.executable, "-IB", str(cloud.ROOT / "bin/hack-af.py")]
        native = str(cloud.ROOT / ("bin/hack-af.cmd" if os.name == "nt" else "bin/hack-af"))
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env["PYTHON"] = sys.executable

        def help_text(cmd, *args):
            result = subprocess.run([*cmd, *args, "--help"], env=env, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        for cmd in (windows, [native]):
            top = help_text(cmd)
            self.assertIn(b"Run on Harbor", top)
            self.assertNotIn(b"cloud", top)
            self.assertEqual(help_text(cmd, "cloud"), help_text(cmd, "harbor"))
            for action in ("quota", "plan", "submit", "status"):
                with self.subTest(launcher=cmd, action=action):
                    self.assertIn(f"hack-af harbor {action}".encode(), help_text(cmd, "harbor", action))
