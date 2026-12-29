"""Check the owner installation patch and, after rollout, the deployed workflow."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = Path(".github/workflows/cloud-policy.yml")


class PolicyWorkflowTests(unittest.TestCase):
    def test_owner_patch_adds_only_the_policy_workflow(self):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "apply", "--whitespace=error-all", "-"], cwd=root, check=True,
                           input=(ROOT / "docs/cloud-policy.patch").read_bytes(), env=env)
            self.assertEqual([p for p in root.rglob("*") if p.is_file()], [root / WORKFLOW])
            self.check_workflow((root / WORKFLOW).read_text(encoding="utf-8"))
        if (ROOT / WORKFLOW).exists():
            self.check_workflow((ROOT / WORKFLOW).read_text(encoding="utf-8"))

    def check_workflow(self, source):
        header, job = source.split("\njobs:\n  refresh:\n")
        self.assertIn("  push:\n    branches: [dev]\n", header)
        self.assertIn("  schedule:\n    - cron: '17 */6 * * *'\n", header)
        self.assertIn("  workflow_dispatch:\n", header)
        self.assertEqual(header.split("\npermissions:\n")[1].splitlines(),
                         ["  actions: read", "  contents: read", "  issues: write"])
        self.assertEqual(source.count("permissions:"), 1)
        self.assertNotRegex(source, r"pull_request|issue_comment|environment:|secrets\b|HARBOR")
        for check in ("github.repository == 'zhoubay/hack-af'", "github.ref == 'refs/heads/dev'",
                      "github.event.repository.default_branch == 'dev'", "github.ref_protected",
                      "github.run_attempt == '1'", "group: hack-af-sponsor-policy", "cancel-in-progress: false"):
            self.assertIn(check, job)

        before, checkout, refresh = job.split("\n      - name: ")
        self.assertEqual(source.count("uses:"), 1)
        self.assertRegex(checkout, r"uses: actions/checkout@[0-9a-f]{40}\s")
        for check in ("ref: ${{ github.sha }}", "sparse-checkout: tools", "persist-credentials: false"):
            self.assertIn(check, checkout)
        self.assertNotIn("env:", header + before + checkout)
        for binding in ("QUICK_USERS: ${{ vars.HACK_AF_QUICK_USERS }}",
                        "QUICK_PAUSED: ${{ vars.HACK_AF_QUICK_PAUSED }}", "GH_TOKEN: ${{ github.token }}"):
            self.assertIn(binding, refresh)
        self.assertEqual(source.count("github.token"), 1)
        self.assertEqual([line.strip() for line in source.splitlines() if line.strip().startswith("run:")],
                         ["run: python3 -IB tools/cloud_policy_refresh.py"])
