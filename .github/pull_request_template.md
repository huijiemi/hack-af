## What changed and why

- Give the parent commit and link any PRs or branches you built on.
- Credit contributors and disclose AI tools, model versions and human interventions.
- List rule IDs added, modified or removed. For a test or documentation change, state which behavior must stay the same.
- Explain where each parameter or aggregate table came from and how to reproduce it.

## Evidence

Describe the expected benefit, failure modes, affected inputs and rollback plan.
Link a public comparison if available. Explain lost valid cases or other regressions.

- [ ] I reviewed the diff against the current target branch.
- [ ] I updated the rule catalog, source explanations and tests where applicable.
- [ ] The predictor contains no per-input answers, learned weights, database retrieval or outside services.
- [ ] I have permission to share the changes and their supporting material.
- [ ] All evidence is from development data. No private targets or credentials are included.
