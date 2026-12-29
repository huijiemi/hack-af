# Enabling sponsored full comparisons in #32

[中文](#中文) · [Contributor guide](cloud.md) · [Issue #39](https://github.com/zhoubay/hack-af/issues/39)

## Owner rollout

1. Review the [workflow patch](cloud-full.patch) after the handler is on
   protected `dev`. In a separate owner change, run `git apply --check docs/cloud-full.patch`,
   then `git apply docs/cloud-full.patch` and review the workflow diff. If
   already applied, skip this step. Both commands must use the same protected
   job, concurrency group and reservation history. Keep the pause switch,
   project credentials and branch checks in place.
2. Leave the Actions repository variable `HACK_AF_FULL_DAILY_LIMIT` unset or
   `0` to decline full requests without reserving a slot. Invalid values also
   decline full requests. Quick keeps its own existing behavior. For an
   authorized pilot under the existing access policy, set the variable to
   `1` for one project-wide full reservation per UTC day. It applies even to
   the owner. All shared limits and introductory allowances still apply.
3. Before opening general access, measure an authorized hosted full control.
   Use a trusted topic branch with a harmless documentation-only change to
   `submission/RULES.md` so both predictors match in behavior. Record the
   baseline and candidate SHAs, valid counts, verifier time, end-to-end time,
   Actions minutes and actual Hub usage for `hack-af-full-COMMENT_ID`. Check
   for 1,000 ties and no retries. Verify the charge in the project usage
   ledger. A missing API cost is unknown. Check failures and slow candidates
   before raising the budget.
4. Set a positive decimal count without leading zeros for the approved UTC
   daily budget. Publish availability and the allowance in #32. Set the count
   to `0` to stop new full reservations. To pause both tiers use
   `HACK_AF_QUICK_PAUSED=true`. Changes affect new workflows. Check queued
   requests and existing Hub jobs separately. Never retry a timed-out job
   before checking whether it is still running.

## Sizing the pilot

The fixed panel runs two predictors serially. Each executes once per case.
The local timing control used [dev at a897363](https://github.com/zhoubay/hack-af/commit/a897363379dd0e47a2a99fcce0692045318a0fe4)
on both sides, seed 42, the checked development kit and the unmodified
`improve/tests/verify.py`. The offline Linux amd64 container had 2 CPUs,
4 GiB RAM, Python 3.11.18 and NumPy 2.2.6. Timing excludes the image build
and data installation.

On 2026-12-29 this control took **485.26 s** wall time and 442.46 CPU
seconds for 2,000 predictions. Both sides scored 0.1926677 with 1,000/1,000
valid cases on `afdb-v6-af2-dev-v1`. The report was 2,147,947 bytes, within
the 4 MiB import limit. The old 600 s limit left just 115 s for variability
or a slower candidate. The proposed full timeout is 2.47 times this one
local measurement. Hosted performance still needs a pilot.

| Scope | Quick | Full |
| --- | ---: | ---: |
| Predictions per trial | 24 | 2,000 |
| Verifier time limit | 600 s | 1,200 s |
| Harbor client deadline | 25 min | 30 min |
| Actions launch step / job | 35 / 50 min | 35 / 50 min |

The full verifier allows 0.6 seconds per prediction on average, including
scoring and overhead. A slow predictor can still exhaust it. Keep one
oracle trial, no model and no retries. The client deadline includes queuing,
builds, transfer and download. It cannot guarantee remote cancellation.

At [Harbor's published sandbox rates](https://hub.harborframework.com/pricing)
on 2026-12-29, assuming two billed physical cores and 4 GiB for one sandbox,
the hourly estimate is `2 × $0.1561032 + 4 × $0.0264132 = $0.4178592`.
The measured 485.26 s would cost about **$0.056** at that rate.
At the verifier limit that is about **$0.139** for verification alone.
The separate oracle sandbox, setup and GitHub Actions can add costs. Neither
the reservation count nor the client deadline enforces a dollar ceiling.

## 中文

本地离线对照用同一个 `dev` 基线跑完 2,000 次预测，实测耗时 **485.26 秒**，
两侧各 1,000 条全部有效。原有 600 秒只剩约 115 秒余量，因此完整评测放宽到
1,200 秒，快评不变。按上方公开费率折算，实测时长对应验证器费用约 **0.056 美元**，
跑满时限约 0.139 美元。尚未实测云端账单。

1. 处理程序合入受保护的 `dev` 后，由所有者另行审查[工作流补丁](cloud-full.patch)。
   先运行 `git apply --check docs/cloud-full.patch`，再运行 `git apply docs/cloud-full.patch`，
   核对工作流差异。两档共用同一队列和预约记录。已应用时跳过这一步。
2. 仓库 Actions 变量 `HACK_AF_FULL_DAILY_LIMIT` 留空或设为 `0` 时关闭完整评测，
   格式错误时也拒绝预约。快评保持原有规则。经授权试运行时可设为 `1`，全项目每天
   按 UTC 共一次，所有者也受限。每次仍会占用适用的共享额度和新人额度。
3. 全面开放前，在可信分支仅修改 `submission/RULES.md` 的说明文字，获授权后做一次
   云端对照。确认 1,000 对全部有效且平局，没有重试。记录两个提交号、验证器和端到端
   耗时、Actions 分钟数与 `hack-af-full-评论编号` 的 Hub 实际用量和费用。费用缺失
   不能按零计算。上方估算仅覆盖验证器，实际账单还可能包含其他环境和准备开销。
4. 核对实测费用后，按预算设置不带前导零的正整数，在 #32 公布开放情况和日限。
   设为 `0` 可关闭新的完整评测，`HACK_AF_QUICK_PAUSED=true` 暂停两档。
   上述设置只影响新触发的工作流。客户端超时后，先核对排队情况和 Hub 任务状态。
