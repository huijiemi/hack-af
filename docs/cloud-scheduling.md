# Fair scheduling for sponsored evaluations

[中文](#中文) · [Issue #40](https://github.com/zhoubay/hack-af/issues/40) · [Contributor guide](cloud.md)

## Owner rollout

The [sponsored workflow](../.github/workflows/cloud-quick.yml) switches Quick
to parallel scheduling when it reaches protected `dev`. It includes pause
replies and recovery. Full requires a [separate owner rollout](cloud-rollout.md).
Keep the existing #32 reservation history.

1. Pause new requests with `HACK_AF_QUICK_PAUSED=true`. Follow the
   [policy procedure](cloud.md#refresh-the-public-policy) and drain the old
   workflow. Check for outstanding Harbor jobs before switching.
2. Before reopening the pool, set **both** repository
   variables under **Settings → Secrets and variables → Actions → Variables**.

   | Variable | What it limits | Suggested first setting |
   | --- | --- | ---: |
   | `HACK_AF_PROJECT_CONCURRENCY` | All active grants in the project | 4 |
   | `HACK_AF_USER_CONCURRENCY` | Active grants per numeric GitHub user ID | 1 |

   Each value must be a positive decimal integer without leading zeros (up to
   20 digits). Missing, empty, zero or malformed values stop new grants. There
   are no fallback limits. Change either variable independently for subsequent
   workflow runs. Already dispatched work keeps its slots. Lowering a limit
   suspends new grants in that scope until usage drops below the new limit.
   Daily and introductory quotas are separate from concurrency limits.
3. Keep the dev-only `harbor-private` environment. Only the worker evaluation
   step receives its key. The isolated refill job has [Actions write
   permission](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
   solely to [wake the same workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)
   on `dev`. It has no checkout or contributor inputs. Review this permission
   and the hourly recovery schedule, which consumes Actions time even when idle.
4. Once merged, run the workflow manually on `dev` while paused to check the empty queue.
   Restore service and refresh the policy in #32. A live pilot requires a
   separately authorized request. Never replay old comments to test rollout.

## Queue and recovery

Only a new eligible #32 comment enters the queue. Admission and dispatch
share one Actions concurrency group. Validation, package preparation,
Harbor and result reporting run outside it. Each contributor's first pending
comment ID takes precedence even if a later preflight finishes earlier.
A grant moves its contributor to the back of the rotation. One reservation
comment records both the existing quota debit and the run that owns the slot.
Keep all bot comments intact. The scheduler reads up to 100 pages of 100
comments and stops on an incomplete scan. Plan a ledger migration before
reaching that limit.

Workers rebuild from pinned Git objects, verify both tips immediately before
launch and report only verified scores or fixed status messages. A stale
request is declined. A reservation made before a later failure still counts
against quota. Once enabled, Full uses the same queue, per-user rotation,
active counts, pause switch and quotas as Quick. A Quick request followed by
a Full request for the same commit needs two reservations.

A completed launch batch wakes the scheduler. **Run workflow** on `dev` also
checks outstanding requests and can start eligible queued work. Pause first
for recovery only. The hourly sweep handles lost runners. Once the original
Actions run ends, grants without launch intent can be cancelled. With intent,
the worker checks Harbor by receipt or the unique hosted job named
`hack-af-quick-COMMENT_ID` or `hack-af-full-COMMENT_ID` in the project
organization. A missing, ambiguous, unreachable or still active job keeps
its slot. There is no automatic retry or time-based release. If Harbor
confirms the job ended without verified scores, Quick reports `failed` and
Full reports `incomplete`. Confirmed cancellations report `cancelled`. If the
outcome stays unknown, inspect the original Actions run and the project
Harbor account before intervening. Do not delete receipts, resubmit or
infer cancellation from elapsed time.

## 中文

本版[工作流](../.github/workflows/cloud-quick.yml)合入受保护的 `dev` 后，
快评将使用并发调度、暂停回复和中断恢复。完整评测需[所有者另行启用](cloud-rollout.md#中文)。
启用后两档共用同一队列、按账号轮转的顺序、并发上限、暂停开关和评测额度。
同一提交先跑快评再跑完整评测，共占两个预约名额。

1. 先按[策略刷新步骤](cloud.md#维护者刷新公开额度)暂停新请求，等旧工作流和 Harbor 任务结束。
2. 恢复开放前，在仓库 **Settings → Secrets and variables → Actions → Variables**
   分别填写 `HACK_AF_PROJECT_CONCURRENCY`（全项目）和 `HACK_AF_USER_CONCURRENCY`（每个
   GitHub 用户 ID）。建议首次填 4 和 1。两者均为必填正整数，无默认或兜底值。
   后续调整任意一项，新工作流运行时读取。下调不会中断已经发出的任务。
3. 核对唤醒任务的 `actions: write` 权限和每小时一次的恢复检查。
   后者在空闲时也会消耗 Actions 时间。
   合入后保持暂停，在 `dev` 手动触发检查空队列，再恢复并刷新策略。
4. 同一账号按请求顺序执行，不同账号轮流获得名额。排队不扣额度，预约后失败仍计入用量。
   保留 #32 上的机器人记录。手动触发也会调度等待中的任务，只做恢复时先暂停。
   超时后会只读查询 Harbor，无法确认结束时继续占用名额。确认取消则返回 `cancelled`。
   若任务已结束但没有核验通过的分数，快评返回 `failed`，完整评测返回 `incomplete`。
   状态不明时请复核原 Actions 运行和 Harbor 中的 `hack-af-quick-评论编号` 或
   `hack-af-full-评论编号`，不要删除记录或重复提交。
