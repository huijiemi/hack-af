# Reporting a security or data issue

Keep sensitive details out of issues, PRs, commit messages and Actions logs.
This includes credentials, unexpected access to files, private case IDs and
reference structures. Stop the run if you encounter material outside the
public development split.

- During private review, contact the maintainer through the private channel
  used to arrange access. If GitHub shows **Security → Report a vulnerability**,
  you can use that private form.
- If neither channel is available, ask the maintainer for a private contact
  route without describing the issue. Send only a commit ID, the affected
  component, a short impact statement and a minimal example using public or
  synthetic inputs. Redact account details and paths.
- Maintainers should acknowledge privately, determine the affected revisions,
  restrict access to affected artifacts, rotate any exposed credentials, and
  verify a fix on a clean runner before resuming affected evaluations.

## Reviewing a contribution

Run host commands only from a trusted checkout. A fork can change its
Makefile, workflow, tests and evaluator. Review those changes before approving
a run. A successful static audit leaves human white-box review pending.
Keep runner hosts disposable, repository permissions read-only and organizer
data, private tokens and shared Docker daemons out of contributor jobs.

The public review covers the current development branch and its frozen
benchmark. Send scoring discrepancies that involve only public data through
the [evaluation issue template](.github/ISSUE_TEMPLATE/evaluation.md).
Report a potential disclosure privately even when it also changes a score.
