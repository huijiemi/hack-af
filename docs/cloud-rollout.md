# Enabling sponsored full comparisons in #32

[中文](#中文) · [Contributor guide](cloud.md) · [Issue #39](https://github.com/zhoubay/hack-af/issues/39)

## Owner rollout

The [workflow in this revision](../.github/workflows/cloud-quick.yml) accepts
Quick requests and replies to them during a pause. Full still needs a
separately authorized workflow change. The hosted Full cost check is pending.

1. Once the scheduler and both handlers reach protected `dev`, review the
   [Full patch](cloud-full.patch) on a fresh branch from `dev`. Run
   `git apply --check docs/cloud-full.patch` before applying it locally with
   `git apply docs/cloud-full.patch`. Review `git diff -- .github/workflows/cloud-quick.yml`.
   Only the comment filters in `enqueue` and `paused` should change. Both
   should recognize Quick and Full. If both already do, skip the patch.
   Obtain the owner's approval for the exact workflow change before publishing.
2. Check the [shared policy](cloud.md#refresh-the-public-policy) and
   [concurrency settings](cloud-scheduling.md) before enabling the trigger.
   Limit access to the pilot group first. Enabling Full grants it to every
   account eligible for Quick. Both use one queue and share the personal and
   project daily limits and the cumulative newcomer allowance. Each reservation
   uses one slot.
3. Before opening general access, measure an authorized hosted full control.
   Use a trusted topic branch with a harmless documentation-only change to
   `submission/RULES.md` so both predictors match in behavior. Record the
   baseline and candidate SHAs, valid counts, verifier time, end-to-end time,
   Actions minutes and actual Hub usage for `hack-af-full-COMMENT_ID`. Check
   for 1,000 ties and no retries. Verify the charge in the project usage
   ledger. A missing API cost is unknown. Check failures and slow candidates
   before expanding access.
4. Confirm full availability in #32 and refresh the shared policy after
   changing settings. To pause both tiers use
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

本版[工作流](../.github/workflows/cloud-quick.yml)已支持快评及其暂停回复。
完整评测仍需所有者另行授权修改工作流，云端费用尚待实测。

本地离线对照用同一个 `dev` 基线跑完 2,000 次预测，实测耗时 **485.26 秒**，
两侧各 1,000 条全部有效。原有 600 秒只剩约 115 秒余量，因此完整评测放宽到
1,200 秒，快评不变。按上方公开费率折算，实测时长对应验证器费用约 **0.056 美元**，
跑满时限约 0.139 美元。

1. 调度和两档处理程序合入受保护的 `dev` 后，从最新 `dev` 新建分支并审查
   [完整评测补丁](cloud-full.patch)。先运行 `git apply --check docs/cloud-full.patch`，
   再在本地运行 `git apply docs/cloud-full.patch`。用
   `git diff -- .github/workflows/cloud-quick.yml` 确认只修改了 `enqueue` 和 `paused`
   的评论过滤条件，两处都应识别快评和完整评测。若已支持两档，跳过补丁。
   发布工作流改动前须由所有者另行授权具体变更。
2. 启用触发条件前，核对[共享额度](cloud.md#维护者刷新公开额度)和[并发设置](cloud-scheduling.md#中文)，
   先将准入范围限制在试运行账号内。启用后，具备快评资格的账号也可以申请完整评测。
   两档共用队列、个人和项目的每日额度及新人累计额度，每次预约占一个名额。
3. 全面开放前，在可信分支仅修改 `submission/RULES.md` 的说明文字，获授权后做一次
   云端对照。确认 1,000 对全部有效且平局，没有重试。记录两个提交号、验证器和端到端
   耗时、Actions 分钟数与 `hack-af-full-评论编号` 的 Hub 实际用量和费用。费用缺失
   不能按零计算。上方估算仅覆盖验证器，实际账单还可能包含其他环境和准备开销。
4. 核对实测费用后，在 #32 公布完整评测开放情况。修改配置后刷新共享额度。
   设置 `HACK_AF_QUICK_PAUSED=true` 可暂停两档。
   上述设置只影响新触发的工作流。客户端超时后，先核对排队情况和 Hub 任务状态。
