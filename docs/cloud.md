# Sponsored quick experiments

[中文](#中文) · [Request thread #32](https://github.com/zhoubay/hack-af/issues/32)

Keep your signed-in coding agent on your machine. It edits the predictor and
reads the result. Hack-AF pays for one private Harbor job using no model.
Use a trusted clone, Git and Python 3.11+ on Windows, macOS or Linux. No Docker,
Harbor account, Linux VM or model API key is required on your machine.

## Try one change

1. Start a topic branch from current official `dev`. Edit the predictor and
   explain the new rule in `submission/RULES.md`. Review your diff and Git
   identity before committing. Keep credentials, sensitive inputs and unrelated
   changes out of the entire branch. Do not run untrusted predictors locally.
2. Preview the exact request with `bin/hack-af cloud plan`. The offline check
   uses committed HEAD and the locally fetched official dev. In PowerShell
   use `.\bin\hack-af.cmd` in place of `bin/hack-af` for every command.
3. Push the reviewed branch to the project or a direct fork under your account.
   The project must be able to read the branch. A private fork may be inaccessible
   to Actions. Use an authorized topic branch in the project in that case.
   Keep private repositories private.
4. Paste the single line printed by the preview in [#32](https://github.com/zhoubay/hack-af/issues/32)
   **once**. Alternatively, authenticate to GitHub.com using `gh` or a GitHub
   token (`GH_TOKEN` or `GITHUB_TOKEN`) and run the submit command below.
   Use one submission method per candidate. An edited comment cannot start a run.

```sh
bin/hack-af cloud plan
bin/hack-af cloud submit --confirm
bin/hack-af cloud status --request COMMENT_ID --wait
```

Use the number after `#issuecomment-` in the request link. If the wait expires,
check #32 or run status again. The job can continue. Use `--timeout 1800`
to wait up to 30 minutes. You can read the answer entirely on GitHub.

The bot reports the means, signed difference, valid counts and wins/ties/losses
on the first 12 development cases with seed 42. A negative result is useful.
A second authorized attempt needs a new candidate commit. Keep the branch
unchanged until the bot has reserved its slot. If dev changes first, update
your branch and preview again. A request shares your GitHub identity, branch,
commit IDs and summary with repository readers. The pushed branch also exposes
its contents and author metadata to those with access.

## From feedback to a PR

Only `submission/` is taken from the candidate for remote execution. A catalog
change and up to 32 new standalone `tests/test_*.py` files may accompany it.
The trusted builder checks file types, size, names, ancestry and submission
rules. The private package carries the pinned baseline, public development kit,
candidate predictor and fixed task scripts. Harbor runs a transfer-only oracle
and grades both predictors in a separate, offline verifier. Project credentials
stay on the Actions runner. This workflow never calls a hosted model or needs
access to your agent subscription.

When authorized, open a regular predictor PR against dev. Link the quick result
and explain the change. [GitHub Actions](../.github/workflows/compare.yml) tests
the proposed merge against its base on 1,000 cases. Both must be fully valid
and the candidate mean must improve. Cloud quick results do not count towards
the leaderboard, archive, blind evaluation or automatic promotion. No local
`improve --auto-pr` step is needed for this route.

## Maintainers

- [The workflow](../.github/workflows/cloud-quick.yml) accepts new requests
  only in #32 on protected default branch dev in zhoubay/hack-af. By default,
  the owner and GitHub-classified collaborators or members of this private
  repository can participate. Public visibility disables automatic collaborator
  access. The optional repository Actions variable `HACK_AF_QUICK_USERS`
  replaces the collaborator default with comma-separated numeric GitHub user IDs
  without spaces. The owner retains access.
- Set `HACK_AF_QUICK_PAUSED=true` to pause new requests. Close #32 to block
  pending requests at the live check. Check Hub separately before cancelling
  any previously submitted job. On a timeout, look up `hack-af-quick-COMMENT_ID`
  in the project account before considering a new attempt.
- Reuse the dev-only [harbor-private environment](hub-sync.md). Its
  `HARBOR_API_KEY` needs access to the project's private temporary packages,
  hosted jobs and trial downloads in `zhoubay`. Only the launch step receives
  it. Never put this key in a fork, comment, client, candidate or model agent.
- Each UTC day allows 6 project reservations and 5 per GitHub user. Keep the
  bot's reservation comments intact. They count even on failure. The workflow
  serializes reservations and rejects duplicate candidate commits for the day.
  Each accepted request authorizes one trial without retries. Time limits and
  counts limit use but do not guarantee a dollar ceiling. Monitor both the
  [Hub balance](https://hub.harborframework.com/pricing) and Actions minutes.

## 中文

用自己已登录的编程助手写规则，用项目的 Harbor 账号跑实验。你的电脑只需 Git、
Python 3.11 以上版本和可信的项目副本。无需 Docker、WSL、Harbor 账号或模型 API 密钥。

1. 从最新的官方 `dev` 新建工作分支。修改 `submission/`，在 `RULES.md` 说明依据。
   检查全部改动和 Git 署名，确认没有密钥或私人资料后提交。只评已提交的 HEAD。
2. 在 Windows 运行 `.\bin\hack-af.cmd cloud plan`。在 macOS 或 Linux 上用
   `bin/hack-af cloud plan`。这步只在本地预览。
3. 确认愿意分享后，把分支推到有权限的项目分支，或项目能读取的本人直接 fork。
   如果项目读取不到私有 fork，改用获准的主仓库工作分支，保持仓库私有。
4. 把预览输出中以 `/hack-af quick` 开头的整行贴到 [#32](https://github.com/zhoubay/hack-af/issues/32)。
   也可以登录 GitHub CLI 后运行 `cloud submit --confirm`。二选一，每次只发一条。
5. 等待机器人回复。用 `cloud status --request 评论编号 --wait` 也能查询。
   等待超时后可重复查询，切勿直接重复申请。

仓库读者可以看到你的 GitHub 身份、分支、提交号和分数。项目把候选预测器送到私有
Harbor 任务，单独核验开发集前 12 条。你的 Agent 留在本机，使用原有订阅。
每人每天最多 5 次，全项目每天最多 6 次，按 UTC 日期计算。预约后即占用名额，
相同提交当天不会重复运行。未经授权不要重复试验、开 PR 或归档。

想合入时向 `dev` 发普通 PR。GitHub Actions 独立比较最新基线和拟合并版本的
1,000 条结果。双方必须全部有效，候选均分严格提高。快速评测只帮助判断下一步改什么。
