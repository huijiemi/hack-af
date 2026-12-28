"""Contribution controller contracts. No live credentials, models or network."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from tools import contribute as app, community, improve


BASE = "a" * 40
CANDIDATE = "b" * 40


def cli(*argv):
    return app.options().parse_args(list(argv))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.refresh = self.swap(app, "refresh")
        self.github = self.swap(app.improve_publish, "GitHub")
        self.pin = self.swap(app.improve, "pin", return_value=BASE)
        self.check = self.swap(app.doctor, "check", return_value=0)
        self.preflight = self.swap(app.publish_preflight, "inspect")
        self.probe = self.swap(app.doctor, "probe", side_effect=self.git)

    def swap(self, module, name, **kwargs):
        mock = patch.object(module, name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    @staticmethod
    def git(*args):
        if args[-1] == "--is-shallow-repository":
            return "false"
        if args[-1] == "upstream":
            return "git@github.com:zhoubay/hack-af.git"
        if args[-1] == "origin":
            return "https://github.com/other/hack-af"
        raise AssertionError(args)

    def test_selects_trusted_upstream_and_refreshes_before_pin_and_checks(self):
        order = Mock()
        for attr in ("refresh", "pin", "check"):
            order.attach_mock(getattr(self, attr), attr)
        plan = app.prepare(cli("plan"))
        self.assertEqual([c[0] for c in order.mock_calls], ["refresh", "pin", "check"])
        self.assertEqual(plan["base_commit"], BASE)
        self.assertEqual(plan["branch"], "upstream/dev")
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["task"], "T001")
        self.assertEqual(plan["tier"], "quick")
        self.github.assert_not_called()
        self.preflight.assert_not_called()

    def test_rejects_fork_main_unknown_task_and_secret_bearing_url(self):
        for args in [("--branch", "origin/dev"), ("--branch", "main"), ("--branch", "dev"),
                     ("--task", "free text")]:
            with self.assertRaises(ValueError):
                app.prepare(cli("plan", *args))
        self.probe.side_effect = None
        for url in ("https://secret@github.com/zhoubay/hack-af.git",
                    "https://github.com/zhoubay/hack-af.evil", "file:///srv/local"):
            self.probe.return_value = url
            with self.assertRaisesRegex(ValueError, "trusted remote") as ctx:
                app.prepare(cli("plan"))
            self.assertNotIn("secret", str(ctx.exception))
        self.refresh.assert_not_called()

    def test_cached_is_read_only_and_no_flag_abbreviation(self):
        args = cli("plan", "--no-fetch", "--task", "T002")
        self.assertEqual(app.prepare(args)["status"], "cached")
        self.refresh.assert_not_called()
        for flag in ("--online", "--auto-pr"):
            with self.assertRaisesRegex(ValueError, "Cached"):
                app.prepare(cli("plan", "--no-fetch", flag))
        with redirect_stderr(StringIO()):
            for flag in ("--no-fetch", "--auto"):
                with self.assertRaises(SystemExit):
                    cli("start", flag)
        self.github.assert_not_called()

    def test_readiness_and_publication_fail_closed(self):
        with patch.object(app.supervisor, "start") as start:
            self.check.return_value = 1
            self.assertEqual(app.dispatch(cli("start"))["status"], "blocked")
            self.check.return_value = 0
            self.preflight.return_value = {"status": "blocked"}
            self.assertEqual(app.dispatch(cli("start", "--auto-pr"))["status"], "blocked")
            self.preflight.assert_called_once_with(app.ROOT, main="upstream/dev", base=BASE)
            start.assert_not_called()
        for kind in ("fork_creation_possible", "read_checks_passed"):
            self.preflight.return_value = {"status": kind}
            plan = app.prepare(cli("plan", "--auto-pr"))
            self.assertEqual((plan["status"], plan["tier"]), ("planned", "extended"))

    def test_submission_avoids_read_only_work_even_for_existing_claim(self):
        with self.assertRaisesRegex(ValueError, "Read-only"):
            app.prepare(cli("start", "--task", "T003", "--auto-pr"))
        self.refresh.assert_not_called()
        self.preflight.assert_not_called()
        self.preflight.return_value = {"status": "read_checks_passed"}
        board = community.brief()
        board["suggested_task"] = "T003"
        with patch.object(community, "brief", return_value=board):
            self.assertEqual(app.prepare(cli("plan", "--auto-pr"))["task"], "T001")
            self.assertEqual(app.prepare(cli("plan"))["task"], "T003")
            board["suggested_submission"] = None
            with self.assertRaisesRegex(ValueError, "available"):
                app.prepare(cli("plan", "--auto-pr"))

    def test_no_remote_prose_enters_session_or_plan(self):
        board = community.brief()
        board["tasks"][0].update(prompt="private arbitrary instructions", status="active", issue=22)
        with patch.object(community, "brief", return_value=board):
            plan = app.prepare(cli("plan", "--online"))
            self.assertNotIn("private arbitrary", json.dumps(plan))
            self.assertEqual((plan["coordination"], plan["issue"]), ("active", 22))
            board["tasks"][0]["status"] = "unavailable"
            with self.assertRaisesRegex(ValueError, "No available"):
                app.prepare(cli("plan", "--task", "T001", "--online"))


class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        root = patch.object(app, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        self.plan = dict(status="planned", task="T001", issue=20, branch="origin/dev",
                         base_commit=BASE, budget_sec=90, auto_pr=False, tier="quick")

    def start(self, auto=False):
        if auto:
            self.plan.update(auto_pr=True, tier="extended")
        with patch.object(app.supervisor, "start", return_value=dict(status="starting")) as start:
            result = app.launch(self.plan)
            directory, command = start.call_args.args
            self.assertEqual(command[:4], [app.sys.executable, "-IB",
                                           str(self.root / "tools/improve.py"), "improve"])
            args = improve.options().parse_args(command[3:])
            improve.validate(args)
            self.assertEqual(args.out, directory / "trial")
            self.assertEqual((args.agent, args.budget, args.research_task), ("session", 90, "T001"))
            self.assertEqual((args.base, args.no_fetch, args.auto_pr), (BASE, True, auto))
            self.assertFalse(result["reconnected"])
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.directory = directory
            self.run_id = result["run"]

    def test_reconnect_never_silently_upgrades_publication_or_budget(self):
        self.start()
        with patch.object(app.supervisor, "status", return_value={"status": "ready"}), \
                patch.object(app.supervisor, "start") as start:
            self.assertTrue(app.launch(self.plan)["reconnected"])
            for changes in ({"budget_sec": 10}, {"auto_pr": True}):
                with self.assertRaisesRegex(ValueError, "different budget"):
                    app.launch(dict(self.plan, **changes))
            row, = app.dispatch(cli("list"))["runs"]
            self.assertEqual(row["run"], self.run_id)
            start.assert_not_called()

    def test_private_directories_and_traversal(self):
        for run in ("../../other", ".", "ANY", "0" * 13):
            with self.assertRaisesRegex(ValueError, "run ID"):
                app.dispatch(cli("status", run))
        other = self.root / "private"
        other.mkdir(mode=0o700)
        (app.workspace() / ("f" * 12)).symlink_to(other)
        with self.assertRaisesRegex(ValueError, "private run"):
            app.dispatch(cli("status", "f" * 12))

    def test_status_returns_unconfirmed_without_resubmitting_and_handles_changed_pr(self):
        self.start(auto=True)
        trial = self.directory / "trial"
        trial.mkdir(mode=0o700)
        row = dict(base_commit=BASE, research_task="T001", status="improved", delta=0.01,
                   candidate_commit=CANDIDATE, eligible=True, publication="unconfirmed")
        data = dict(start=BASE, rounds=[row], tier="extended")
        (trial / "run.json").write_text(json.dumps(data))
        with patch.object(app.supervisor, "status", return_value={"status": "failed"}), \
                patch.object(app.improve_publish, "GitHub") as client:
            failed = app.dispatch(cli("status", self.run_id))
            self.assertIn("before retrying", failed["attention"])
            client.assert_not_called()
            row.update(publication="created", pull_request=dict(candidate=CANDIDATE,
                                                               base_branch="dev", number=19))
            (trial / "run.json").write_text(json.dumps(data))
            self.assertTrue(app.dispatch(cli("status", self.run_id))["pr"].endswith("/pull/19"))
            client.assert_not_called()
            client.return_value.api.return_value = {
                "number": 19, "base": {"repo": {"full_name": app.PROJECT}, "ref": "main"}}
            moved = app.dispatch(cli("status", self.run_id, "--online"))
            self.assertEqual(moved["github"], {"status": "pr_changed"})
            client.return_value.api.assert_called_once_with("repos/zhoubay/hack-af/pulls/19")
            row["research_task"] = "T003"
            (trial / "run.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "does not match"):
                app.dispatch(cli("status", self.run_id))

    def test_local_instructions_keep_handoff_and_distinguish_audit_and_replication(self):
        path = self.root / "instruction.md"
        source = (improve.ROOT / "improve/instruction.md").read_text().replace("@BASE@", BASE)
        for task in ("T001", "T002", "T003"):
            path.write_text(source)
            improve._assign(path, task, BASE)
            content = path.read_text()
            self.assertIn(community.task_prompt(task), content)
            self.assertIn("## Handoff", content)
            self.assertIn(BASE, content)
            if task == "T003":
                self.assertNotIn("Edit `submission/", content)
                self.assertIn("unchanged", content)
            if task == "T002":
                self.assertIn("replication", content)
