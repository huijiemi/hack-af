# Reviewed Quick evidence

The ID is `Q` plus the original [#32](https://github.com/zhoubay/hack-af/issues/32)
request comment ID. The bot adds machine-readable evidence to its existing
completion reply after verifying all 12 pairs. This includes the Actions run,
request, patch and development archive fingerprints, and ordered numeric score pairs. The marker is
visible in the comment source. It contains no code, commit prose, Harbor IDs
or trial logs. A timestamp establishes submission order within this project.
It cannot establish authorship or adoption.

## Choose permissions

The project can retain request metadata (including GitHub account, submission
time and commits), official results, per-case scores and hashes of code changes
for source review. These fingerprints let reviewers identify possible overlaps
even when the full patch is unavailable.
Two optional permissions are off by default. Use either or both with
`bin/hack-af harbor plan` and repeat the same options with `harbor submit`.

- `--public-credit` permits naming your account in public research credits
  and on the leaderboard after adoption review.
- `--archive-code` permits permanent storage of the complete diff, including
  deleted lines, context, catalog and tests, and use of the commit subject
  as a proposed hypothesis. Check the entire diff and subject before opting in.

For an existing request, the submitting account can post a separate unedited
comment in #32. For example, `/hack-af consent Q8184537485 public-credit`
allows attribution alone. Use `archive-code` alone for storage alone or
`public-credit archive-code` for both. The latest declaration replaces both
choices. Use `none` to decline both. This comment requests no evaluation.
For an already published record, also request a correction with its ID.
Changing a choice cannot remove existing copies from Git history.

## Maintainer import

Use trusted tools on a full checkout containing the current upstream dev
history and the exact candidate Git objects. Fetch the identified commits
without checking out or executing contributor code. Use the dedicated
repository App on a trusted host with read access to Issues, Actions and
contents. Keep credentials out of candidate checkouts.

```sh
python3 -IB tools/quick_experiments.py Q8184537485 Q8184754718
python3 -IB tools/quick_experiments.py Q8184537485 Q8184754718 --write
```

The first command previews pins. The second writes proposed JSON files here
and leaves the index unchanged. Duplicate IDs are harmless. Conflicting files
stop the import. Use `--hypothesis "Reviewed description"` on one ID to
correct a missing or misleading commit subject. The record identifies the
source of that text. A host with its own read-only App client can call
`tools.quick_experiments.stage(repo, client, ids, write=True)` instead.

Verify the submitter's identity and rights, baseline, patch, permissions,
official receipt, and hypothesis. A request ID identifies the original
comment and `result` identifies the bot completion in #32. `consent` identifies
the request or subsequent permission comment. The importer also checks the
dispatch and successful workflow for new receipts. Historical bot replies
from before evidence capture must identify the exact pair and show 12 valid
cases on both sides. Unavailable case rows, dataset and run ID are explicitly
`null`. Never estimate rows from aggregate scores. Missing source objects
require further investigation before import.

After review add each exact digest to `REVIEWED` in
[`tools/quick_experiments.py`](../../tools/quick_experiments.py) in a
maintainer PR with the files. For a correction, regenerate in a clean working
copy with the old file set aside, review the change and reason, and update
the pin and dependent decisions together. A pin preserves reviewed evidence
only. Follow the [research credit process](../../docs/credits.md) separately
to link a source to a final implementation. No Quick evidence can register a
score, qualify a PR for promotion or change Git co-authors.
