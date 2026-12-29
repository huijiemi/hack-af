---
name: hack-af-explore-policy
description: Plan and interpret paired development experiments for an open Hack-AF predictor improvement. Use after the project has established the assignment, permissions, panel and budget.
---

## Explore predictor decisions

Use this method for open experiments. A replication keeps the original
intervention fixed. An independent reading starts with the source alone.
This method grants no permission to spend, publish or access other data.

### Keep two records

* **Case record.** Pair by ID within a run. Record length, visible sequence
  signals, the original decision and its alternatives, the branch taken,
  the resulting structure and both scores and validity states. Compare a
  cluster of failures with successful chains of similar length and composition.
  Inspect references only during permitted analysis. Keep IDs, references,
  evaluation order and other cases' state out of inference.
* **Experiment record.** Pin the base, candidate fingerprint, public data,
  environment, seed and panel. Before measuring, write down the observation,
  competing explanations, affected group, control group, predicted changes and
  the next action for each outcome. Mark any selection made after seeing scores.
  Keep detailed rows in the private working area and summarize the evidence
  within the handoff limits.

### Choose a test that can change the plan

For each of at least five possibilities, give a specific input pattern, the
decision that differs from the baseline, expected gains and losses, and a
rejection criterion. Count changes of one threshold as a single mechanism.
Rank the alternatives by which explanations a test could eliminate.

| Observation | Discriminating test |
| --- | --- |
| A local signal helps only in some contexts | Compare a local correction with a chain-wide change. Trace which decisions survive decoding and geometry checks. |
| Different ranking rules return the same structure | Inspect the candidate set. If the desired shape was never generated, change generation. Otherwise locate where pruning or ranking discarded it. |
| Previously strong cases regress | Test whether a signal available at prediction time can preserve the old decision. Count improvements lost by adding that condition. |
| Two mechanisms both look promising | Compare the baseline, A alone, B alone and both on the same panel. Check shared wins, new losses and interactions case by case. |
| The same base scores differently in two runs | Check the data, predictor, image, numerical libraries and seed. Report drift separately and use within-run pairs for the primary result. |

Use the entire selected panel for each comparison. New research defaults to
`full` (1,000 public cases, seed 42). A smaller diagnostic requires explicit
selection. Never silently shorten a run. If the budget permits, make two
feedback-driven revisions or attempts to falsify the hypothesis. For each,
record what changed your mind and why you kept or dropped the intervention.
Remove a component or disable the rule to test whether the simpler version
retains the gain. Mark missing comparisons as untested.

### Freeze and explain the result

Document the rule, parameter sources and limitations in `submission/RULES.md`.
Use synthetic inputs to test boundaries, rejection paths and invariants.
Freeze the implementation and selection rationale before independent verification.
Report the paired mean fixed-residue TM-score change, valid counts, wins,
ties, losses, largest regressions and examples where both methods still fail.
Failures count as zero. Show how much of the net change comes from a narrow
group or a few large gains. Distinguish planned checks from exploratory ones.

Summarize the mechanism and credits in `proposal.md`, decisions and outcomes in
`experiments.json` and component comparisons in `ablation.json` when handing
off a task. Close with one reusable observation, the experiment it suggests
and a counterexample that would overturn it. Public development results
cannot establish blind generalization.
