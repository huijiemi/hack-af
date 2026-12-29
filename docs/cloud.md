# Sponsored development comparisons

[中文](#中文) · [Request thread #32](https://github.com/zhoubay/hack-af/issues/32)

Keep your signed-in coding agent on your machine. It edits the predictor and
reads the result. Hack-AF pays for one private Harbor job using no model.
Use a trusted clone, Git and Python 3.11+ on Windows, macOS or Linux. No Docker,
Harbor account, Linux VM or model API key is required on your machine.

## Choose a panel

Check [#32](https://github.com/zhoubay/hack-af/issues/32) for **full availability**
before posting. The owner must [enable the full trigger](cloud-rollout.md)
separately. Both commands share access rules and limits. Neither requires a PR, a
previous run or a positive score.

| Choice | Preview | Cases reported from one paired run |
| --- | --- | --- |
| Debug quickly (default) | `bin/hack-af cloud plan` | First 12 |
| Measure the whole panel | `bin/hack-af cloud plan --tier full` | First 12, first 100, all 1,000 |

For full, the exact single-line form is `/hack-af full OWNER/hack-af BRANCH BASE40 HEAD40`.
Use the preview to fill in both 40-character commit IDs. Choose `quick` in
place of `full` for a short run. The two predictors use the same public
development cases in ID order and seed 42. The three full rows overlap.
Each reports mean fixed TM-scores, candidate minus dev, valid counts and
wins/ties/losses. The sign can change as more cases are included.

## Check availability before sharing

`bin/hack-af contribute plan --level auto --budget 30m` prefers a working local
trial setup. With a trusted full clone but no local trial runtime it returns
`cloud_quick` from cached official dev. Add `--online` for a read-only allowance
estimate or use `bin/hack-af cloud quota` with GitHub CLI or a host token.
Both read the same policy and reservations in #32. Neither pushes, posts or
reserves a slot. **Reservations measure usage.** Six reservations leave 994
slots under a 1,000 cap and zero under a six-slot cap. Never infer a limit
from a count, an announcement or a configuration example. The old
`--intro-limit` option is accepted but ignored.

| Field | How to read it |
| --- | --- |
| `status`, `source`, `as_of`, `age_seconds` | Check the policy link and age. `open` describes the pool. Personal access still needs verification. |
| `checked_at` | UTC time of this check, even when the policy is unknown. Only `as_of` dates the public signal. |
| `user_daily_remaining`, `project_remaining` | Separate balances since midnight UTC. Only `project_unlimited: true` confirms the project cap is off. |
| `lifetime_remaining` | Public newcomers under default access share one allowance per account across all days. Reviewed credit ends this tier. |
| `available` | Smallest applicable balance. A null value implies capacity only with `unlimited: true`. |

Use a fresh trusted checkout for the local reviewed credits. A credit is a
research attempt (including a [browser review](browser.md)) or PR attribution
accepted and pinned on official dev. Pending requests are excluded. Actions
rechecks access and limits before reservation.

For `cloud_deferred`, a paused pool, zero or unknown capacity, keep the branch,
base and candidate SHA locally. Do not push or apply. Missing, expired, edited
or unverified policy yields `unknown` and a nonzero `cloud quota` exit code.
Use current dev to read automatic announcements. For `unknown`, check the
[refresh job](#refresh-the-public-policy) and GitHub access. For a daily
limit, recheck after midnight UTC. Refresh dev and preview again before sharing.

## Try one change

1. Start a topic branch from current official `dev`. Edit the predictor and
   explain the new rule in `submission/RULES.md`. Review your diff and Git
   identity before committing. Keep credentials, sensitive inputs and unrelated
   changes out of the entire branch. Do not run untrusted predictors locally.
2. Preview the exact request with `bin/hack-af cloud plan`. The offline check
   uses committed HEAD and the locally fetched official dev. In PowerShell
   use `.\bin\hack-af.cmd` in place of `bin/hack-af` for every command.
3. Check capacity and authorization before sharing. Public pool participants must
   push to their own direct public fork. With an upstream origin, use
   `--repo LOGIN/hack-af` on both plan and submit. Private collaborators,
   listed accounts and the owner may also use an authorized project branch.
   The project must be able to read the branch. A private fork may be inaccessible
   to Actions. Use an authorized topic branch in the project in that case.
   Keep private repositories private.
4. Paste the single line printed by the preview in [#32](https://github.com/zhoubay/hack-af/issues/32)
   **once**. Alternatively, authenticate to GitHub.com using `gh` or a GitHub
   token (`GH_TOKEN` or `GITHUB_TOKEN`) and run the submit command below.
   Use one submission method per candidate and tier. An edit cannot start a run.
   Match the preview options on submit, including `--tier full` for a full run.

```sh
bin/hack-af cloud plan --tier full
bin/hack-af cloud submit --tier full --confirm
bin/hack-af cloud status --request COMMENT_ID --wait --timeout 3000
```

Use the number after `#issuecomment-` in the request link. If the wait expires,
check #32 or run status again. The job can continue. A full result marked
`incomplete` has invalid predictions (scored zero) or lacks a verified report.
Missing or unverified cases prevent publication of any scores. Check with a
maintainer before resubmitting. A negative delta with all cases valid is a
completed result.

With [pause replies enabled](#enable-pause-replies), a new Quick or Full request during a
pause gets one `declined` reply. The wait exits with code 1. Nothing was queued
or charged. Keep the commit. After reopening, check the quota, refresh dev and
submit a fresh request. Old requests never restart automatically.

You may upgrade the same candidate from quick to full on the same UTC day
with a **new request** if authorized and within quota. Quick and full share
personal and project daily limits and the cumulative newcomer allowance.
Each reservation uses one slot, even if the run fails. Quick followed by full
uses two slots. With only one slot left, you can choose full directly.
The bot rejects duplicate candidate/tier pairs for that day. Keep the branch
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

When authorized, open a regular predictor PR against dev. Link the sponsored result
and explain the change. [GitHub Actions](../.github/workflows/compare.yml) tests
the proposed merge against its base on 1,000 cases. Both must be fully valid
and the candidate mean must improve. Both sponsored tiers are advisory and do not count towards
the leaderboard, archive, blind evaluation or automatic promotion. No local
`improve --auto-pr` step is needed for this route.

## Maintainers

- [The workflow](../.github/workflows/cloud-quick.yml) accepts new requests
  only in #32 on protected default branch dev in zhoubay/hack-af. By default,
  the owner and GitHub-classified collaborators or members of this private
  repository can participate. Public visibility enables the introductory and
  reviewed tiers above. A list of comma-separated numeric GitHub IDs without
  spaces in `HACK_AF_QUICK_USERS` replaces **both** defaults. The owner retains
  access. Keep this list for a limited pilot.
- Set `HACK_AF_QUICK_PAUSED=true` to pause new requests. Close #32 to block
  pending requests at the live check. Check Hub separately before cancelling
  any previously submitted job. On a timeout, look up `hack-af-quick-COMMENT_ID`
  or `hack-af-full-COMMENT_ID` in the project account before considering a new attempt.
- Reuse the dev-only [harbor-private environment](hub-sync.md). Its
  `HARBOR_API_KEY` needs access to the project's private temporary packages,
  hosted jobs and trial downloads in `zhoubay`. Only the launch step receives
  it. Never put this key in a fork, comment, client, candidate or model agent.
- Keep the bot's reservation comments intact, including old ones. They count
  even on failure. A positive newcomer cap requires the entire issue history.
  Incomplete scans stop the request (100 pages for history, 10 for a day).
  The workflow serializes both tiers. Legacy reservations count as quick.
  Each accepted request authorizes one trial without retries. Time limits and
  counts limit use but do not guarantee a dollar ceiling. Monitor both the
  [Hub balance](https://hub.harborframework.com/pricing) and Actions minutes.

### Refresh the public policy

The [refresh workflow](../.github/workflows/cloud-policy.yml) runs automatically
on `dev`. Check **Actions → hack-af · Refresh sponsor policy** and verify that
`bin/hack-af cloud quota` links to the bot's **Sponsor policy** comment in #32.
Use current dev. Older clients only recognize manual replies.

- The job checks on pushes to `dev` and at 00:17, 06:17, 12:17 and 18:17 UTC.
  A policy change is published on the next check. Unchanged announcements
  renew after 11 hours, normally twice a day. Choose **Run workflow → dev**
  for an immediate check. [Scheduled runs may be delayed](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
  After 24 hours without a verified update the client reports `unknown`.
  Age starts when GitHub creates the run, including queue time.
- Quick and full share the same policy. The job publishes only
  state, access mode and limits. It needs no environment approval, Harbor key,
  candidate, reservation or trial. Restricted access still defers for non-owners.
  An invalid setting produces a pause signal and a failed check.
- Set `HACK_AF_QUICK_PAUSED=true` to stop new jobs. To invalidate the estimate
  immediately, the owner can post `/hack-af policy paused` in #32. That signal
  blocks automatic reopening for 24 hours or until a new owner refresh.
  After reopening, the owner can post `/hack-af quick policy` to supersede it.
  This manual fallback still uses the original quick workflow and may require
  approval. A newer automatic observation can satisfy a pending refresh.
  With pause replies enabled, a verified decline also blocks an older open
  estimate. Late replies to requests predating a refresh cannot undo it.

### Enable pause replies

After the handler reaches `dev`, the owner applies [cloud-paused.patch](cloud-paused.patch)
in a separate workflow PR. On a new branch from current `dev`, run
`git apply --check docs/cloud-paused.patch`, then `git apply docs/cloud-paused.patch`.
Review the diff and submit only `.github/workflows/cloud-quick.yml` to `dev`.
The patch appends a sibling job called `paused`. Leave the paid `quick` gate
intact. Until this lands, paused requests still get skipped.

To verify without a trial, post `/hack-af quick policy` as owner in #32.
While paused, check for a `paused` response. After reopening, post that line
again and check for a fresh `open` response with limits. Neither check fetches
a candidate or spends a Harbor slot. To roll back, remove the `paused` job first.

### Optional daily limits

In **Settings → Secrets and variables → Actions → Variables**, edit the
[repository variable](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables)
`HACK_AF_QUICK_USERS`. Keep the existing ID list if access is restricted.
Use the literal `default` prefix only to select the default access policy.

| Value | Access | Daily limits (user / project) |
| --- | --- | --- |
| Unset | Default | None / none |
| `27,41` | Owner and IDs 27 and 41 | None / none |
| `27,41;user=0;project=50` | Same list and owner | None / 50 |
| `default;user=5;project=0` | Default | 5 / none |
| `default;user=5;project=50` | Default | 5 / 50 |

Include both fields in this order, without spaces. Use `0` to disable either
cap or a positive decimal integer without leading zeros to enable it. Invalid
settings decline requests before reservation. New runs count all reservations
since 00:00 UTC, including failures and reservations made while limits were off.
The user cap includes the owner. When enabled, reviewed public contributors
receive the smaller of that cap and one plus their reviewed credit count.
Same-day duplicate checks apply even when both shared limits are off.

### Newcomer allowance

In [Actions → Variables](https://github.com/zhoubay/hack-af/settings/variables/actions),
edit the repository variable `HACK_AF_QUICK_USERS`. This only affects public
participants without reviewed credit under default access. It grants no access
to a private repository and cannot override an ID list. Keep any existing
list and daily settings. Add or change `;intro=…` **last**, without spaces.

| Value | Effect on newcomers |
| --- | --- |
| `default;intro=0` | Disable introductory runs |
| `default;intro=5` | Five reservations total across all days |
| `default;intro=unlimited` | Remove the cumulative cap |
| `default;user=2;project=50;intro=5` | Five total, at most two per day, sharing 50 daily slots |

Omitting `intro` restores one reservation. Use a nonnegative integer without
leading zeros or lowercase `unlimited`. Daily limits apply independently.
Changes affect new workflow runs. Earlier reservations count, even during an
unlimited period. Raising the cap from one to five leaves four after one use.
After the first reviewed credit, only the reviewed policy applies.

**Optional separate variable.** The existing workflow forwards only
`HACK_AF_QUICK_USERS` for these limits. To use a standalone repository variable,
the owner must first add this line next to `QUICK_USERS` in **both**
[cloud-quick.yml](../.github/workflows/cloud-quick.yml) and
[cloud-policy.yml](../.github/workflows/cloud-policy.yml) on `dev`.

```yaml
HACK_AF_QUICK_INTRO_LIMIT: ${{ vars.HACK_AF_QUICK_INTRO_LIMIT }}
```

Then set `HACK_AF_QUICK_INTRO_LIMIT` to e.g. `5` and omit the inline field.
Conflicting values or malformed settings decline new requests before reservation.

## 中文

用自己已登录的编程助手写规则，用项目的 Harbor 账号跑实验。你的电脑只需 Git、
Python 3.11 以上版本和可信的项目副本。无需 Docker、WSL、Harbor 账号或模型 API 密钥。

两档使用相同的参与资格，均无需先开 PR、跑快评或取得正向结果。默认 `quick` 用开发集
前 12 条排查问题。需要评估整体效果时，先看 [#32](https://github.com/zhoubay/hack-af/issues/32)
是否已开放 `full`。所有者须另行[启用完整评测的工作流触发条件](cloud-rollout.md#中文)。
完整请求格式为 `/hack-af full OWNER/hack-af BRANCH BASE40 HEAD40`，用预览生成两个
40 位提交号。两版预测器按相同 ID 顺序、随机种子 42 各跑 1,000 条公开开发样本。
机器人从这一次运行中分别汇总前 12 条、前 100 条和全部 1,000 条。每行给出双方
固定对应 TM-score 均值、候选减基线的差值、有效数和胜平负。三行样本重叠，不能相加。

在完整克隆中运行 `bin/hack-af contribute plan --level auto --budget 30m`。
本地实验工具齐全时优先本地运行，缺少 Docker 等工具时返回 `cloud_quick`。
加 `--online` 或单独运行 `bin/hack-af cloud quota` 可只读估算名额，Windows
请把命令入口换成 `.\bin\hack-af.cmd`。两者都读取 #32 的可信策略和预约记录，
不会推送、发评论或预约。**预约数只表示用量。** 同样是 6 次预约，上限为 1,000 时
还剩 994 次，上限为 6 时才用完。不要从用量、旧公告或配置示例推断上限。
旧参数 `--intro-limit` 仍可传入，已不参与计算。

- 核对 `source`、`as_of` 和 `age_seconds`。`status` 为 `open` 时仍需确认个人准入。
  `checked_at` 是本次查询的 UTC 时间，即使状态未知也会返回。公开状态的时间以 `as_of` 为准。
- `user_daily_remaining` 和 `project_remaining` 分别表示个人、项目在本 UTC 日的余额。
  仅当 `project_unlimited` 为 `true` 时，才可确认没有项目上限。
- 公开仓库默认准入下，新人按账号累计计算 `lifetime_remaining`，跨天不重置。
  本地只统计官方 dev 固定的已审核研究记录（含[网页审查](browser.md#中文)）和 PR 署名。
  获得首条审核记录后结束新人阶段。
- `available` 取所有适用余额的最小值。值为空时，只有 `unlimited` 为 `true` 才表示不限次。
  排队请求不计入估算，机器人会在预约前复查。

策略缺失、过期、被编辑或无法验证时，`cloud quota` 返回 `unknown` 和非零退出码。
若计划为 `cloud_deferred`、评测暂停、名额未知或为零，请保留本地分支，记录基线和候选提交号，
不要推送或发申请。请用最新 dev 读取自动公告，并检查 GitHub 访问权限和[刷新任务](#维护者刷新公开额度)。
每日额度在 UTC 零点重置。恢复时需更新 dev 并重新预览。

1. 从最新的官方 `dev` 新建工作分支。修改 `submission/`，在 `RULES.md` 说明依据。
   检查全部改动和 Git 署名，确认没有密钥或私人资料后提交。只评已提交的 HEAD。
2. 在 Windows 运行 `.\bin\hack-af.cmd cloud plan`。在 macOS 或 Linux 上用
   `bin/hack-af cloud plan`。这步只在本地预览。完整评测加 `--tier full`。
3. 核对名额和分享授权。公开体验及贡献额度只能使用本人直接创建的公开 fork。
   如果 origin 指向主仓库，预览和提交都加 `--repo 用户名/hack-af`。
   私库协作者、白名单账号和所有者也可推到有权限的项目分支。
   如果项目读取不到私有 fork，改用获准的主仓库工作分支，保持仓库私有。
4. 把预览输出中以 `/hack-af quick` 或 `/hack-af full` 开头的整行贴到 [#32](https://github.com/zhoubay/hack-af/issues/32)。
   也可以登录 GitHub CLI 后运行 `cloud submit --confirm`，完整评测用
   `cloud submit --tier full --confirm`。二选一，每次只发一条。
5. 等待机器人回复。用 `cloud status --request 评论编号 --wait` 也能查询。
   完整评测可加 `--timeout 3000` 等待 50 分钟。超时后可重复查询，切勿直接重复申请。

启用暂停回复后，暂停期间的每条有效新申请会收到一次 `declined` 回复，
等待命令以退出码 1 结束。申请未排队、未扣费。请保留提交，恢复开放后重新查名额、
更新 dev、预览并发起新申请。旧申请不会自动执行。

仓库读者可以看到你的 GitHub 身份、分支、提交号和分数。项目把候选预测器送到私有
Harbor 任务中，由独立验证器评测。你的 Agent 留在本机，使用原有订阅。
有无效预测时按零分计，并在完整评测中标记 `incomplete`。报告缺失或核验失败时不发布分数。
双方全部有效且差值为负，仍是一次完成的评测。

两档共用个人和项目的每日额度及新人累计额度。每次预约占一个名额，预约后失败也计数。
同一 UTC 日内，同一个候选提交每档只能预约一次。获得授权且名额充足时，可以先跑快评，
再用同一提交发一条新的完整评测申请，合计占两个名额。只剩一个名额时也可直接选完整评测。
旧版预约按快评计入。

想合入时向 `dev` 发普通 PR。GitHub Actions 独立比较最新基线和拟合并版本的
1,000 条结果。双方必须全部有效，候选均分严格提高。两档云端结果只供参考，
均不计入排行榜、归档、盲评或自动晋级。

### 维护者刷新公开额度

[刷新工作流](../.github/workflows/cloud-policy.yml)合入 `dev` 后自动运行。
在 **Actions → hack-af · Refresh sponsor policy** 查看运行结果。用最新 `dev` 的
`cloud quota` 核对公告链接是否指向 #32 的 **Sponsor policy** 机器人评论。
旧版客户端只识别手动刷新回复。

- 合入 dev 以及每天北京时间 02:17、08:17、14:17、20:17 自动检查。配置变化后在下次
  检查时发布，未变化的公告满 11 小时才续发，通常每天两条。需要立即检查可选
  **Run workflow → dev**。有效期从 GitHub 创建任务时算起，含排队时间。超过 24 小时
  没有有效更新时返回 `unknown`。请保留原评论。
- 快评和完整评测共用额度策略。自动任务只公布开关、准入模式和上限。无需环境审批，
  不公开名单，不读取 Harbor 密钥，不拉取候选代码，不预约也不评测。白名单模式下，
  客户端仍不能确认非所有者的资格。配置无效时发布暂停信号并报告检查失败。
- 设置 `HACK_AF_QUICK_PAUSED=true` 可暂停新申请。要立即撤销旧估算，所有者可在 #32
  单独发 `/hack-af policy paused`。该指令在 24 小时内阻止自动恢复。重新开放后，
  如需提前解除，可由所有者发 `/hack-af quick policy`。手动刷新仍走原快评工作流，
  可能需要环境审批。更新的自动公告也可满足尚未收到回复的刷新请求。
  启用暂停回复后，可信的暂停回执也会让先前的开放估算失效。刷新前的旧申请即使迟到
  才收到回执，也不会覆盖已发布的新公告。

### 启用暂停回复

处理程序合入 `dev` 后，所有者从最新 `dev` 新建分支，依次运行
`git apply --check docs/cloud-paused.patch` 和 `git apply docs/cloud-paused.patch`。
核对差异后，单独向 `dev` 提交 `.github/workflows/cloud-quick.yml` 的 PR。
[补丁](cloud-paused.patch) 只在 `quick` 旁新增同级的 `paused` 任务，保留原付费任务的暂停条件。
它合入前，暂停期间的申请仍会被跳过。

所有者可在 #32 发 `/hack-af quick policy` 验证。暂停时应收到 `paused`，
恢复后重新发一条，应收到带最新上限的 `open`。两次验证都不会获取候选代码或消耗
Harbor 评测名额。如需回退，先移除 `paused` 任务。

### 维护者设置每日上限

在仓库 **Settings → Secrets and variables → Actions → Variables** 中编辑
`HACK_AF_QUICK_USERS`。已有白名单时保留原数字 ID 列表，在末尾追加
`;user=5;project=50`。例如 `27,41;user=5;project=50` 仍只允许所有者和列出的两个账号，
每个账号每天最多 5 次，全项目最多 50 次。采用默认访问规则时写 `default;user=5;project=50`。
**不要用 `default` 替换需要保留的白名单。**

两项按顺序填写，不加空格。填 `0` 关闭对应上限，或填不带前导零的正整数启用。
只保留原 ID 列表也可关闭两项上限。格式错误时拒绝预约。设置对新触发的工作流生效，
统计从当天 UTC 00:00（北京时间 08:00）起的全部预约，包括不限次期间和预约后失败的任务。
个人上限也适用于所有者。启用个人上限时，公开参与者在首次贡献审核通过后，
每日可用次数取个人上限和「1 加已审核贡献数」中的较小值。暂停新申请仍使用
`HACK_AF_QUICK_PAUSED=true`。

### 调整新人累计体验次数

打开 [Actions → Variables](https://github.com/zhoubay/hack-af/settings/variables/actions)，
新建或编辑仓库变量 `HACK_AF_QUICK_USERS`。只对公开仓库默认准入下尚无审核贡献的账号生效。
私库、所有者、白名单账号和已有审核贡献者的规则不变。保留原有白名单和每日上限，
将 `;intro=…` 放在最后，不加空格。**不要用 `default` 覆盖已有白名单。**

| 变量值 | 新人可用次数 |
| --- | --- |
| `default;intro=0` | 关闭新人体验 |
| `default;intro=5` | 跨天累计 5 次 |
| `default;intro=unlimited` | 取消累计上限 |
| `default;user=2;project=50;intro=5` | 累计 5 次，个人每天最多 2 次，全项目每天共用 50 次 |

可填不带前导零的非负整数或小写 `unlimited`。恢复默认可写 `intro=1`。
保存后对新触发的工作流生效，个人和项目日限仍有效。历史预约不会清零，
包括不限次期间和预约后失败的任务。例如已用 1 次，调到 5 次后还剩 4 次。
首条贡献通过审核后，按已有审核记录的规则计算。

若想单独设置 `HACK_AF_QUICK_INTRO_LIMIT`，需由所有者先按[上方示例](#newcomer-allowance)
在 `dev` 的快评和自动刷新两个工作流中同时绑定该变量，再填写 `5` 等值并移除内嵌的 `;intro=…`。
仅创建独立变量不会生效。两处数值冲突或格式错误时会拒绝新预约。
