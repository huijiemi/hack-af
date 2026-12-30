# Contribution attribution

## Rollout on dev

1. Review the workflow changes and merge the infrastructure PR. Verify
   [the registration process](../records/quick-experiments/README.md)
   with the dedicated App. It polls #32 and integrated predictor PRs hourly
   on the maintainer's host. It opens at most one registration PR at a time.
   Review the evidence files, permissions and proposed pins before merging.
   The App never merges or executes a proposed predictor.
2. Observe the [review workflow](../.github/workflows/contribution-attribution.yml)
   on open PRs. Until the owner requires the status, its result is informational.
   The default mode reports unresolved cases as failed. During the pilot,
   `HACK_AF_ATTRIBUTION_MODE=advisory` allows unresolved reviews to pass
   with a comment. Verification errors still fail. Inspect missed matches
   and false positives against the actual diffs and [author declarations](collaboration.md#quick-attribution).
3. For enforcement, remove the advisory variable or set it to `strict`.
   Refresh open PRs by running **Review contribution sources** on dev with
   each PR number. Verify the status on the exact head. In the
   [dev review ruleset](https://github.com/zhoubay/hack-af/rules/30679320),
   add **Contribution attribution** as a required status check from GitHub
   Actions. Keep the existing promotion and workflow integrity checks.
   Only the owner can make this change. Keep strict mode while required.
4. The check refreshes on PR updates, discussion changes and dev pushes.
   Re-run from current dev if a run was interrupted or a duplicate PR head
   was closed. Resolve conflicts first. Only PRs that change the predictor
   need a declaration. A new base or head requires a fresh decision.
5. After a two-parent merge, the App replays pre-merge decisions, checks the
   actual tree and latest permission and proposes a credit record. Missing
   consent delays public display. Reviewed corrections take priority. The
   [Full registration](../records/README.md#register-a-full-promotion) remains
   separate. A result still needs 1,000 valid cases per side and a strictly
   higher mean. Credit only annotates that registered row.

## Replaying the #43 example

The two [original](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184537485)
and [subsequent](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184754718)
requests share a baseline. Both [first](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184614102)
and [second](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184824819)
official receipts report 12 valid pairs. Neither includes individual scores.
The two legacy records store edit fingerprints and receipt digests. Neither
contains a code snapshot or grants public credit.

With both Git objects available locally, run this from the trusted checkout.

```sh
python3 -IB tools/attribution_review.py \
  --base a897363379dd0e47a2a99fcce0692045318a0fe4 \
  --candidate c99a59332c5c649a0e49d4bd4130101adb8fef14
```

The raw scanner finds both records. The PR check excludes a submitter's own
exact request only after verifying the account and either the head or the
complete patch digest. In an offline PR
replay with no citation it requested review of **Q8184537485** alone.
Both changes removed the same [line in secondary()](https://github.com/zhoubay/hack-af/blob/a897363379dd0e47a2a99fcce0692045318a0fe4/submission/predict.py#L35)
in rule R001. Check the cap of 25 and penalty after 15 residues. Matching
scores alone cannot establish this relationship.

The live [PR #42](https://github.com/zhoubay/hack-af/pull/42) already cited
the earlier work. To simulate an omission, the read-only replay hid the PR
description. The proposed merge `df0d88a9a3942f7dc9a4050f848bfa2b44e4b33f`
had a different head after the author synced dev, with the same complete
patch as Q8184754718. That self-match should drop out. The unrelated
[PR #53](https://github.com/zhoubay/hack-af/pull/53) at proposed merge
`c325e7b2cdc76b0d9ebd504cdd7cd065c4b44a86` had no hits against these two
records. Test merge SHAs can change when a PR is updated.

The remainder of the replay used temporary PRs, owner comments, permission
and a fictional Full registration. Public credit stayed pending without a
grant. A simulated later opt-in and verified rewrite added the method source
and the linear decoder implementation with tests to one existing Full row.
An independent decision on an equal-scoring control added no adoption.
No real score, authorization, decision or leaderboard entry was created.
The offline regression tests use disposable fixtures and need no GitHub access.

```sh
python3 -B -m unittest discover -s tests -p 'test_attribution*.py'
python3 -B -m unittest discover -s tests -p 'test_quick*.py'
```
