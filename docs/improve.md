# Improve a community rule with Harbor

[中文指南](improve.zh-CN.md)

Each trial starts from a Git commit. An agent tries one interpretable change,
records its experiments and hands back a candidate. A separate verifier and
the community evaluator each rerun both versions. Maintainers decide what
to merge. The next contributor starts from the integrated result.

## Run your first trial

Use a trusted Linux checkout with Git, Python 3.11+, Docker with Compose v2
and Harbor 0.31.0. Run the commands from the repository root. The initial
build needs access to the image registry and package repositories.

```bash
export PATH="$PWD/bin:$PATH"
hack-af improve --prepare-only --out build/start
make setup
hack-af improve --agent oracle --out build/control
```

The first run builds a local task in `build/start/hack-af-improve`. The oracle
resubmits the baseline to test the entire handoff. Its expected reward is zero.
Use a fresh output directory for each run.

By default the CLI fetches `origin/main`. Use `--main upstream/main` in a fork
or `--main main` for your local branch. To reproduce an already fetched pin,
add `--no-fetch --base <full-commit-id>`. The reference must still match.
Only the predictor, catalog, selected documentation and reserved test names
come from that commit. The trusted CLI installation supplies the task code
and checksum-verified public kit. Local edits, credentials and Git history
stay out of the task.

## Choose your agent

For autonomous experiments, set your model provider credential on the host
and set `MODEL` to the corresponding provider/model identifier. The default
agent is Terminus 2. Model usage is billed by your provider. Check permission
to share private code and tool output with that service before starting.
Use `--dry-run` to inspect the Harbor configuration without model calls or
credential validation.

```bash
hack-af improve --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1
```

For supervised Codex or another local controller, launch a session in the
first terminal. Wait for `build/live/session/agent.sock`.

```bash
hack-af improve --agent session --budget 2h --out build/live
```

In a second terminal under the same Linux user, read the instructions and
pass shell commands on stdin. Only the task, container commands and the
finish operation are available. Use a trusted controller. Never type
credentials into the session. Each command has a 240-second timeout.

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

Keep using `exec` to edit and test the rule inside the container. After
`python /opt/af/finish.py` succeeds there, close the session on the host
with `python3 -IB tools/session_client.py build/live/session finish`.
Closing triggers verification.

## Inspect the outcome

The agent edits `/app/repo`, with the frozen baseline at `/opt/base`.
Use `python /opt/af/feedback.py --limit 3` inside the agent for fast feedback.
The agent and verifier use disconnected runtime environments. Only public
AFDB v6 development examples enter the task.

| File under the run directory | What to check |
| --- | --- |
| `hack-af-improve/environment/base.json` | Commit, predictor and data fingerprints |
| `jobs/*/*/artifacts/app/proposal/` | Proposed predictor, rule catalog, optional new tests, rationale, experiment log, ablation and base ID |
| `jobs/*/*/verifier/improvement.json` | Separate Harbor rerun on the first 12 IDs with seed 42 |
| `review/review.md` | Host score change, validity, regressions, runtime, size and publication decision |
| `review/comparison/comparison.json` | Host Docker settings, submission fingerprints and paired evidence |
| `review/changes.patch` and `review/candidate.bundle` | Exact patch and incremental Git bundle relative to the recorded parent |
| `run.json` | Per-round lineage, outcome and any PR link |

Harbor rewards the positive part of the mean fixed-residue TM-score change
only when both versions are fully valid. Ties, regressions and invalid
proposals earn zero. An infrastructure failure is an incomplete trial.
The host reruns the original Runner and Scorer on the chosen public panel.
A zero reward can hide a regression. Inspect the signed delta and individual
cases. The agent's notes and tests require review. Never run untrusted tests
or predictor code directly on the host.

## Continue or submit

```bash
hack-af improve --model "$MODEL" --rounds 2 --budget 1h --out build/relay
hack-af improve --proposal build/try1/jobs/*/*/artifacts/app/proposal --tier extended --out build/check100
```

Each local round gets its own agent budget and a fresh environment. Build and
evaluation time are extra. A positive host result with full validity advances
the temporary baseline. Otherwise the next round keeps its parent. Keep all
round directories together because each bundle depends on its parent.
Multi-round exploration leaves the real main untouched. To propose a sequence
of changes upstream, submit each separately against the latest merged main.

Add `--auto-pr` to a single trial or to a fresh host review of an exported
proposal. The host uses `GH_TOKEN` or `GITHUB_TOKEN` to look up your user,
check the upstream repository, push your topic branch and create a PR.
Contributors use a same-name direct fork with matching visibility. The
publisher attempts to create one if needed. Keep credentials on the
publishing host. Do not mount them in Docker or store them in the repo.

```bash
hack-af improve --model "$MODEL" --budget 2h --auto-pr --out build/submit
```

Publication requires a positive host delta with perfect validity on the
100-case extended panel or the 1,000-case full panel. It uses only a fresh
review in the current process. A quick run or a static `--check-only` review
cannot publish. Only the submission tree, catalog and new tests enter the
commit. GitHub receives the commit and a host-generated summary. The raw
experiment notes and transcripts stay local.

The publisher checks the patch digest, parent, live upstream main and topic
branch. It can reuse the same open PR. Inspect remote state after a network
failure or a concurrent main change. A branch or PR may already exist.
Actions evaluates the proposed merge again. A maintainer reviews white-box
compliance, sources and regressions before merging.

This local task is separate from the versioned Harbor Hub practice release.
Public gains do not establish performance on the private split. The workflow
never enrolls a candidate in the blind contest or writes to the leaderboard.
