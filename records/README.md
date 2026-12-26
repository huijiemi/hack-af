# Development record history

A contribution is an integrated Git revision. A performance record is a reviewed
measurement that improves on every earlier eligible score in its own panel.
Documentation, tests and maintenance stay visible even without measurements.

## Read the timeline

From a full clone on Linux run `make history`. This verifies the public kit,
reads committed Git objects and writes three files in `build/history/`.

| File | Use |
| --- | --- |
| `history.html` | Open offline. Search for a contributor, PR, rule ID or commit, and switch between performance panels. |
| `history.md` | Review milestones and every integrated change in a text diff. |
| `history.json` | Inspect full commit IDs, parents, contributor credits, source and catalog hashes, changes to rules, measurements and panel settings. |

The output is regenerated. Keep your own notes elsewhere. No Docker, online
account or hidden targets are needed. A shallow clone cannot prove ancestry.
Use `git fetch --unshallow` from your configured source if necessary.

Follow the first parent from the branch tip. A merge counts once and includes
authors from newly integrated commits and Git co-author trailers. Squashed
changes need explicit credits in their final commit. Use a merge subject,
a squash subject ending in `(#42)`, or a trailer such as `PR: #42, #43`.
Display names are taken from Git metadata. Email fields are omitted.
Write public-safe commit subjects and names.

Rule changes are relative to the previous integrated snapshot. A rule can
change because its catalog entry or a registered code symbol changed. This
does not detect every possible behavior change. Review the complete patch.

## Record an integrated version

Maintainers first review the code, attribution and provenance of the result.
Use a trusted comparison artifact, or rerun the comparison in a trusted checkout
with a fixed pair of local Docker images. The following commands assume the
target revision is the current HEAD and its first parent is the comparison base.

```bash
revision=$(git rev-parse HEAD)
make compare BASE=HEAD^1 CANDIDATE=HEAD LIMIT=12 OUT=build/milestone
make record REVISION="$revision" REPORT=build/milestone/comparison.json
git add "records/evidence/$revision.json"
git diff --cached -- records/evidence
```

Check the selected version and report before committing. If your main branch
requires PRs, propose this file on a separate branch and review it there.

```bash
git commit -m "Record the reviewed public comparison for $revision"
make history
```

The record command writes one proposed receipt and never commits it.
The history command reads committed receipts only. Importing the same file
twice is harmless. New scores cannot replace an existing receipt. Only earlier
first-parent commits are eligible. Changes or deletions to earlier evidence
cause validation to fail. Use a new revision for a fresh measurement.

### Reusing the PR artifact

Use the `comparison.json` from a verified run and the **integrated** commit ID
as `REVISION`. Only the selected side of the comparison is retained. The
candidate must be compared against its integrated first parent. The final
commit and a CI-generated merge may have different hashes. Their submission,
ZIP and catalog digests must all match. A two-parent integration must also
match the exact PR parents. A squash can reuse the merge result if its parent
matches the tested base. If the base changed, rerun the comparison.
For an initial baseline, `SIDE=base` accepts only the exact measured base commit.

The receipt stores the SHA-256 of the original report, the source hashes,
the measurement settings and the selected public scores. Its case rows are
ordered tuples of ID, length, status and score. Keep the original run for audit.
Hashes establish consistency. They do not authenticate a submitter or prove
that the reported run occurred. Review changes to `records/evidence/`, the
workflows and the tooling as trusted maintainer operations.

## What counts as a record

- Use the first 12 public cases by ID, with the pinned development snapshot,
  seed 42 and 120-second timeout. Three-case quick checks, the old 20-case
  pilot and private results are excluded.
- Compare only identical evaluation settings, including both Docker image IDs.
  Rebuilding the images on unrelated runners can start a separate panel.
  Use the same retained images for continuous comparisons. Each panel has its
  own baseline and record sequence.
- The first fully valid result in a panel is baseline #0. A fully valid mean
  exceeding the previous best by more than 1e-12 sets a record. A tie,
  a recovery below the best, or a run with failed predictions stays visible
  as an evaluation. Scores use all cases, with failed cases worth zero.
  These development labels have no effect on the official contest ranking.
- The delta is measured against the prior best. Unscored commits never inherit
  a parent's score. Backfilling a past measurement can renumber later records.
  Cite the full Git commit as the permanent identifier.

The [first measured submission](evidence/75430feeb922d4b673bf653c09be604d13a58257.json)
is the original import behind V0. Its independent 12-case comparison on the
development set scored 0.180917. The later V0 tooling commit preserved the
same predictor. The [historical pilot](v0.json) used a different sample.
