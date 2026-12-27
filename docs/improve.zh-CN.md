# 用 Harbor 接力改进 hack-af

一轮实验从社区主线的固定提交开始。Agent 交出一条可以解释、撤销和复测的规则改动。维护者通过 GitHub PR 决定是否保留它。下次拉取主线时，所有人都能从已合并的结果继续。

## 从可信克隆开始

在 Linux 上使用 Python 3.11 或更新版本、Git、Docker 和 Compose v2。运行 Agent 需要 Harbor，这版按 0.31.0 验收。模型由参与者选择并承担费用。请在你信任的仓库版本中启动流程。首次构建镜像需要下载固定的基础镜像及依赖。

```bash
export PATH="$PWD/bin:$PATH"
hack-af improve --prepare-only --out build/start
make setup
hack-af improve --agent oracle --out build/control
```

第一条命令默认先抓取 `origin/main`。使用自己的 fork 时加 `--main upstream/main`。离线复现可用 `--no-fetch --base <完整提交号>`。命令会拒绝与所选分支不符的提交。每次使用新的输出目录。未提交的修改、Git 历史、CI 文件和其他工作目录内容不会交给 Agent。对照 Agent 原样提交，预期奖励为零。

## 让 Agent 工作

自动模式使用宿主机上的 Terminus 2。先在宿主机配置与你的模型对应的服务凭据。模型会看到说明、代码和工具输出，在私有阶段请先确认允许提供给所用模型服务。

```bash
hack-af improve --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1
```

也可以把下列操作交给当前的 Codex 会话。宿主机在一个终端中启动监督模式，另一个终端里的本地控制器只通过专用客户端操作容器。等到 `session/agent.sock` 出现后再连接。客户端与会话须使用同一 Linux 用户。

```bash
hack-af improve --agent session --budget 2h --out build/live
```

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

继续用 `exec` 从标准输入发送容器命令。每条调用最多 240 秒。按任务说明完成实验、消融和说明后，在容器中执行 `python /opt/af/finish.py`。看到打包成功后，再在宿主机执行 `python3 -IB tools/session_client.py build/live/session finish`。这会关闭本轮提交并启动独立验证。会话只接受任务读取、容器命令和结束三个操作。请勿把令牌写入交互内容。

## 查看结果

- `hack-af-improve/environment/base.json` 记录起始提交、预测程序和数据指纹。Agent 在 `/app/repo` 修改副本，保留 `/opt/base` 作对照。可用 `python /opt/af/feedback.py --limit 3` 做初筛。
- `jobs/*/*/artifacts/app/proposal/` 是 Agent 的原始提交，含规则说明、实验、消融及基线编号。报告由 Agent 自述。请核查数据来源、解释和回归样本。
- `jobs/*/*/verifier/improvement.json` 来自独立容器。以公开 AFDB v6 开发集按 ID 排序的前 12 条样本、种子 42，分别重跑基线和候选。双方全部有效时，奖励为平均固定残基 TM-score 增量的正值部分。其余情况奖励为零。运行故障须排查，不能算作持平。
- `review/review.md` 和 `review/comparison/comparison.json` 是宿主机在原有隔离 Runner 和 Scorer 中独立复测的结果。查看正负分差、胜平负、有效率、运行时间和代码规模。奖励为零也可能有明显退步。
- `review/changes.patch` 与 `review/candidate.bundle` 保存可复现的修改及相对基线的 Git 提交。宿主机只允许预测程序、规则目录文件和全新测试进入补丁。Agent 的报告留在本地。不要在可信宿主机直接执行候选代码或测试。

## 接力和提 PR

```bash
hack-af improve --model "$MODEL" --rounds 2 --budget 1h --out build/relay
hack-af improve --proposal build/try1/jobs/*/*/artifacts/app/proposal --tier extended --out build/check100
```

多轮实验中的 `--budget` 只计每个 Agent 的工作时间。镜像构建和独立评分另计。每一轮都用新的环境。仅在宿主机测得正增量且两侧完全有效时，后继任务才采用候选作为临时基线。否则保留原基线。每轮目录保留相对上轮的增量包，`run.json` 串起提交链。多轮实验仅用于本地探索。社区接力按独立 PR 逐次审查，每合并一次，下一次工作从新的主线开始。

需要自动投稿时，明确加上 `--auto-pr`。可直接交给 Agent，或在独立的投稿主机重新核验已有产物。发布主机读取 `GH_TOKEN` 或 `GITHUB_TOKEN`，需要查看登录用户、读取上游、写入自己的分支和创建 PR 的权限。其他贡献者使用同名、同可见性的直接 fork。缺少 fork 时，命令会尝试创建。不要在容器、任务、日志或仓库里放入令牌。

```bash
hack-af improve --model "$MODEL" --budget 2h --auto-pr --out build/submit
```

自动 PR 默认用 100 条公开样本重测，也可选 `--tier full` 使用全部 1,000 条。12 条初筛、静态检查、持平、退步和有效性失败均不能单独触发投稿。命令核对补丁、父提交、上游主线和目标分支。主线已更新时重新发起实验。重复提交相同候选会复用已有开放 PR。遇到网络中断请先检查远端分支和 PR。若在推送后主线更新，远端可能已留下分支或 PR。

GitHub Actions 对拟合并结果再做成对比较。合并由维护者决定。练习数据来自 AFDB，公开增量不能说明盲测表现。该工作流与现有 Harbor Hub 练习版本、私有测试集和正式榜相互独立。
