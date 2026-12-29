# Your first contribution

[中文](first-pr.zh-CN.md) · [Project](../README.md) · [Review checklist](../CONTRIBUTING.md)

Start with one reproducible predictor commit. Try your own idea, run a
comparison, then decide whether to share it. A useful loss can go straight
to the [experiment archive](experiment-archive.md). A predictor PR proposes
a promotion to `dev`. You can also ask your [current agent](improve.md#current-session-shortcut)
to run a local Harbor experiment or [review existing evidence](browser.md)
without installing tools.

## 1. Start from official dev

Use a trusted, full Linux amd64 clone with Git, Make, coreutils, tar and
Python 3.11+ with SQLite `deserialize`. You need repository access. If you
already have a direct fork, replace `YOUR-NAME` with its owner.

```sh
git clone git@github.com:YOUR-NAME/hack-af.git
cd hack-af
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream dev
git switch --no-track -c work/first-experiment upstream/dev
git rev-parse HEAD
make start
```

When working directly from the official repository, clone that repository,
skip `git remote add` and substitute `origin` for `upstream`. Unshallow an
incomplete clone before continuing. Confirm the tools come from trusted
upstream. Open `build/history/history.html` to inspect previous changes.
Save the baseline SHA and credit any work you use.

## 2. Check an unchanged baseline

```sh
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/control-static
cat build/control-static/comparison.md
make package ZIP=build/control.zip
```

Expect identical commit IDs and submission SHA-256 values. This is a
static check. The ZIP holds the submitted program and its explanation.
White-box review remains pending. `check` and `package` read the working
tree, while `review` and `compare` read commits. Use fresh output names
when repeating commands.

For an optional measured control, prepare a dedicated Linux amd64 Docker
host. The initial build requires network access.

```sh
make setup
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/control-quick
```

A deterministic, valid baseline should produce 12 valid ties. Investigate
disagreements before interpreting changes.

## 3. Make and measure one experimental commit

Change the implementation in `submission/`. You may adjust a parameter, move
logic into several modules or replace the predictor. Preserve the CLI and
explain the hypothesis, sources, failure modes and AI assistance in
[`submission/RULES.md`](../submission/RULES.md). Include reproducible
provenance for any aggregate data. [Rule IDs](../rules/README.md) are optional.

To reuse archived work, the [Harbor guide](improve.md#choose-archived-inputs-on-the-trusted-host)
shows how to combine multiple `--from-commit` inputs or inspect them using
`--reference-commit`. An archived start can differ from the official baseline.
Keep untrusted code and tests inside isolation.

For a manual experiment, inspect your files before staging. Add only
the intended paths, including any new standalone tests. Use one commit
directly on the official development baseline for archival.

```sh
git status --short
git add -- submission/
git diff --cached --check
git diff --cached --stat
git commit -m "Describe the hypothesis tested by this predictor"
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/candidate-static
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/candidate-quick
cat build/candidate-quick/comparison.md
```

Read the signed mean change, the per-case regressions, validity and runtime.
A 100-case `extended` run can help explain a 12-case result. Both panels are
diagnostic.

## 4. Share the experiment or propose promotion

For archival, inspect the exact Git commit and its associated measurement
before authorizing publication. For an existing direct fork, set `LOGIN`
to your GitHub login and preview on the trusted host.

```sh
bin/hack-af experiments publish --commit "$(git rev-parse HEAD)" --author "$LOGIN" \
    --via-fork --comparison build/candidate-quick/comparison.json --show-patch
```

Follow [confirmation and owner import](experiment-archive.md#fork-handoff-and-direct-publication).
A tag keeps the candidate available without merging. A tied, negative or
unmeasured result can still help the next researcher.

You can open a PR with the Quick result and leave Full pending. Refresh the
official baseline first. If it has moved, prepare the candidate on current
`dev`. To preview the Full comparison locally, run the last two commands.

```sh
git fetch upstream dev
git diff --stat upstream/dev...HEAD
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=full OUT=build/candidate-full
cat build/candidate-full/comparison.md
```

With permission to publish, push your topic branch with
`git push -u origin HEAD` and open a PR to **`zhoubay/hack-af:dev`**. Fill out the
[template](../.github/pull_request_template.md). Keep raw logs, credentials,
private data, ZIPs and build outputs out of Git.

The **Public paired evaluation** checks the proposed merge against its exact
base. Any change inside `submission/`, including `RULES.md`, triggers the
full gate. Changes outside an unchanged submission take the maintenance
path.

In the PR commit's **Checks**, look for **Full 1000**. The arrows show
the base and proposed merge in that order, for both mean fixed TM-score
and valid predictions. The signed change is candidate minus base. The
last field identifies the tested `dev` commit. A completed evaluation
shows scores even on failure. Cancelled or stale runs, manual comparisons
and maintenance checks do not publish a score. Open **Public paired
evaluation** for the decision, the scores for 12, 100 and 1,000 cases and
the run link.

Both sides need **1,000/1,000 valid predictions**. Only the unrounded Full
means decide the score check. A gain passes and a loss blocks merging.
For an exact tie, the [owner must confirm this measurement](branch-policy.md#confirm-a-tie)
with the displayed `/confirm-tie` command in a new PR comment and select
**Re-run failed jobs**. Refresh and retest whenever the PR head or `dev`
changes. If a new measurement ties again, it needs its own confirmation.

Maintainers review the evidence and sources. Once merged, fetch
`upstream/dev` for the shared version. The [development board](../records/README.md)
uses separately reviewed receipts. Blind contest entry is separate.
