"""Run on Harbor. Hack-AF pays for a quick (12 cases) or full (1,000 cases) comparison with dev."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import cloud_policy
from tools.cloud_quota import actions_bot, availability, parse_intro_limit

PROJECT = "zhoubay/hack-af"
ISSUES = f"repos/{PROJECT}/issues"
SPONSOR_ISSUE = 32
REPO = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/hack-af"
SHA = r"[0-9a-f]{40}"
OPTIONS = r"( public-credit)?( archive-code)?"
REQUEST = re.compile(rf"/hack-af (quick|full) ({REPO}) ([A-Za-z0-9][A-Za-z0-9._/-]{{0,127}}) ({SHA}) ({SHA}){OPTIONS}")
WAIT_TIMEOUT = "Timed out waiting for a result. The request may still be pending."
PENDING = {"queued", "running"}
FINAL = {"completed", "incomplete", "declined", "failed", "cancelled"}


def status_state(line, tier="quick"):
    # Keep the tier-specific queue protocol and recognize pre-scheduler Harbor replies.
    name, _, state = line.partition(" · ")
    if name == f"Hack-AF {tier}" or (tier == "quick" and name == "Run on Harbor"):
        if state in PENDING or state in FINAL:
            return state
    return None


def parse_request(body: str) -> tuple[str, str, str, str, str]:
    """Shared, exact grammar for a single issue comment. Never strip user input."""
    match = REQUEST.fullmatch(body) if isinstance(body, str) else None
    if not match:
        raise ValueError("Expected /hack-af quick|full OWNER/hack-af BRANCH BASE40 HEAD40 on one line.")
    tier, repo, branch, base, head, credit, archive = match.groups()
    if tier != "quick" and (credit or archive):
        raise ValueError("Public credit and code archiving options apply to Quick only.")
    if (branch in ("dev", "main") or ".." in branch
            or any(not p or p.startswith(".") or p.endswith((".", ".lock")) for p in branch.split("/"))):
        raise ValueError("Use a valid topic branch, separate from dev and main.")
    if base == head or "0" * 40 in (base, head):
        raise ValueError("Use distinct, nonzero dev and candidate commits.")
    return repo, branch, base, head, tier


def _git(*args):
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(ROOT), *args],
                            env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
    return result.stdout.decode("utf-8", "replace").removesuffix("\n") if not result.returncode else ""


def _remote(name):
    url = _git("config", "--local", "--get", f"remote.{name}.url")
    match = re.fullmatch(rf"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)({REPO})(?:\.git)?",
                         url)
    return match[1] if match else ""


def _baseline():
    for remote in ("origin", "upstream"):
        if _remote(remote).lower() == PROJECT:
            sha = _git("show-ref", "--verify", "--hash", f"refs/remotes/{remote}/dev")
            if re.fullmatch(SHA, sha):
                return sha
    raise ValueError("Fetch dev from zhoubay/hack-af as origin or upstream, or pass --base SHA.")


def plan(args):
    from tools.cloud_task import validate
    repo = _remote("origin") if args.repo is None else args.repo
    branch = args.branch
    if branch is None:
        branch = _git("symbolic-ref", "--quiet", "HEAD").removeprefix("refs/heads/")
    if not repo or not branch:
        raise ValueError("Set --repo OWNER/hack-af and --branch NAME for this checkout.")
    base = _baseline() if args.base is None else args.base
    head = _git("rev-parse", "--verify", "HEAD")
    body = f"/hack-af {args.tier} {repo} {branch} {base} {head}"
    options = (" public-credit" if args.public_credit else "") + (" archive-code" if args.archive_code else "")
    body += options
    parse_request(body)
    validate(ROOT, base, head)
    print(f"Run on Harbor · https://github.com/{PROJECT}/issues/{args.issue}")
    print("Check hack-af harbor quota before sharing your branch.")
    print("Only committed HEAD is evaluated. The remote topic branch must point to it. This command never pushes.")
    print("Use your direct fork or an authorized upstream branch. The project must be able to read it.")
    print("Issue readers will see your GitHub identity, branch, commits and results.")
    print("Review submission/ for private data. The project sends that code to Harbor for evaluation.")
    if args.tier == "full":
        print("Full compares both commits on 1,000 development cases. No PR or previous run is required.")
        print("Before posting, check #32 for full availability. Quick and full each use one shared slot.")
    else:
        print("Quick request metadata, per-case scores and code change fingerprints may be saved for source review.")
        print("Optional --public-credit permits public attribution. --archive-code permits permanent archival "
              "of the complete diff, including tests and context. Review the diff before opting in.")
        print("This request grants" + (options or " neither optional permission") + ".")
    print("The project may spend Actions minutes and Harbor credits to run this comparison.")
    print(body, flush=True)
    return body


class GitHub:
    """Read GitHub.com and post only a confirmed request. Never follow redirects."""

    def __init__(self):
        self.deadline = None
        self.token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        if not self.token:
            try:
                self.token = subprocess.check_output(
                    ["gh", "auth", "token", "--hostname", "github.com"], stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=15, text=True).strip()
            except (OSError, subprocess.SubprocessError):
                pass
        if not self.token or not re.fullmatch(r"[!-~]+", self.token):
            raise ValueError("Sign in to github.com with gh or set GITHUB_TOKEN.")

    def api(self, path, data=None):
        method = "GET" if data is None else "POST"
        timeout = 20 if self.deadline is None else min(20, self.deadline - time.monotonic())
        if timeout <= 0:
            raise ValueError(WAIT_TIMEOUT)
        conn = http.client.HTTPSConnection("api.github.com", timeout=timeout)
        try:
            conn.request(method, "/" + path, None if data is None else json.dumps(data),
                         {"Authorization": "Bearer " + self.token, "User-Agent": "hack-af-cloud",
                          "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != (200 if data is None else 201):
                raise ValueError(f"GitHub {method} returned HTTP {response.status}. Check access and refs.")
            return json.loads(response.read())
        finally:
            conn.close()


def intro_option(parser):
    parser.add_argument("--intro-limit", type=parse_intro_limit, metavar="N|unlimited",
                        help="Deprecated and ignored. Only the current sponsor policy sets this limit.")


def _deferred(reason, policy=None):
    result = dict(status="unknown", source=None, as_of=None, age_seconds=None,
                  available=None, unlimited=False, personal_remaining=None, lifetime_remaining=None,
                  user_daily_remaining=None, project_remaining=None, project_unlimited=None,
                  advisory=True, issue=SPONSOR_ISSUE, reason=reason + " Keep the candidate commit locally.")
    if policy:
        result.update(policy)
    return result


def quota(client):
    """Use only a fresh sponsor signal and the reservation ledger, never issue prose."""
    uid = client.api("user")["id"]
    project = client.api(f"repos/{PROJECT}")
    owner = project["owner"]["id"]
    if (project["full_name"].lower() != PROJECT or type(project["private"]) is not bool
            or type(owner) is not int or owner <= 0):
        raise ValueError("Cannot verify the sponsor repository.")
    path = f"{ISSUES}/{SPONSOR_ISSUE}"
    issue = client.api(path)
    if (issue["url"] != "https://api.github.com/" + path or issue["number"] != SPONSOR_ISSUE
            or "pull_request" in issue
            or issue["state"] != "open" or issue["locked"] is not False):
        raise ValueError("Run on Harbor is unavailable. Keep the candidate commit locally.")
    now = datetime.now(timezone.utc)
    policy = cloud_policy.read(client, path, owner, now)
    if policy["status"] == "paused":
        return _deferred("Run on Harbor is paused.", policy)
    if policy["access"] == "restricted" and uid != owner:
        return _deferred("Cannot verify access to the restricted sponsor pool.", policy)
    estimate = availability(client, path + "/comments", now, uid,
                            public=not project["private"] and uid != owner,
                            user_limit=policy["user_limit"], project_limit=policy["project_limit"],
                            intro_limit=policy["intro_limit"])
    return dict(**policy, **estimate, advisory=True, issue=SPONSOR_ISSUE,
                note="Each quick or full reservation uses one shared slot. Pending requests are excluded. "
                     "Actions rechecks access and limits before reserving.")


def estimate_quota():
    """Unknown capacity must never tell a planning agent to go ahead."""
    try:
        estimate = quota(GitHub())
    except (KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError,
            ValueError, http.client.HTTPException):
        estimate = _deferred("Cannot verify a fresh sponsor policy and complete ledger. "
                             "Check GitHub access and the latest policy refresh in #32.")
    # The time of the read is useful even when there is no verified source.
    estimate["checked_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return estimate


def _check_tip(client, repo, branch, sha):
    ref = client.api(f"repos/{repo}/git/ref/heads/{branch}")
    if (ref["ref"] != f"refs/heads/{branch}" or ref["object"]["type"] != "commit"
            or ref["object"]["sha"] != sha):
        raise ValueError("Remote dev or candidate branch moved. Refresh your checkout and plan again.")


def _check_comment(row, issue):
    if (row["issue_url"] != f"https://api.github.com/{ISSUES}/{issue}"
            or type(row["id"]) is not int or not 0 < row["id"] < 10**20):
        raise ValueError("Unexpected GitHub comment.")


def status_command(request, tier, *, issue=None):
    target = f" --issue {issue}" if issue is not None else ""
    timeout = " --timeout 3000" if tier == "full" else ""
    return f"hack-af harbor status{target} --request {request} --wait{timeout}"


def submit(client, issue, body):
    if issue != SPONSOR_ISSUE:
        raise ValueError(f"Only {PROJECT} issue #{SPONSOR_ISSUE} accepts Run on Harbor requests.")
    repo, branch, base, head, tier = parse_request(body)
    login = client.api("user")["login"]
    if repo.lower() != PROJECT:
        fork = client.api(f"repos/{repo}")
        if (repo.lower() != f"{login}/hack-af".lower() or fork["full_name"].lower() != repo.lower()
                or fork["fork"] is not True or fork["parent"]["full_name"].lower() != PROJECT):
            raise ValueError("Use your own direct fork of zhoubay/hack-af or an authorized upstream branch.")
        if fork["private"]:
            print("If the workflow cannot read your private fork, use an authorized upstream branch. "
                  "Keep private code private.")
    target = client.api(f"{ISSUES}/{issue}")
    if (target["number"] != issue or "pull_request" in target or target["state"] != "open"
            or target["locked"] is not False or target["url"] != f"https://api.github.com/{ISSUES}/{issue}"):
        raise ValueError(f"Check that {PROJECT} issue #{SPONSOR_ISSUE} is open and unlocked.")
    _check_tip(client, repo, branch, head)
    _check_tip(client, PROJECT, "dev", base)
    try:
        reply = client.api(f"{ISSUES}/{issue}/comments", {"body": body})
        _check_comment(reply, issue)
        if reply["body"] != body or reply["user"]["login"] != login:
            raise ValueError
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError):
        raise ValueError("Posting was not confirmed. Check the issue before retrying.") from None
    print(f"https://github.com/{PROJECT}/issues/{issue}#issuecomment-{reply['id']}")
    print(status_command(reply["id"], tier, issue=issue))


def _result(client, issue, request, since, tier="quick", *, previous=None):
    marker = f"<!-- hack-af-{tier}:{request} -->"
    # In ascending comment ID order a queued/running update may be superseded
    # on a later page. A terminal reply ends the history for this request.
    latest = None
    for page in range(1, 101):
        query = urlencode({"since": since, "per_page": 100, "page": page})
        rows = client.api(f"{ISSUES}/{issue}/comments?{query}")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Unexpected GitHub comment list.")
        for row in rows:
            author = row.get("user") or {}
            if (not actions_bot(author)
                    or row.get("issue_url") != f"https://api.github.com/{ISSUES}/{issue}"
                    or row.get("updated_at") != row.get("created_at")
                    or type(row.get("id")) is not int or row["id"] <= request):
                continue
            text = (row.get("body") or "").replace("\r\n", "\n")
            first, _, rest = text.partition("\n")
            state = status_state(rest.partition("\n")[0], tier)
            if first == marker and state and len(rest) <= 8192 and all(c.isprintable() or c == "\n" for c in rest):
                # Queue metadata is an HTML comment on GitHub. Keep it out of terminal output too.
                latest = state, rest.partition("\n<!-- hack-af-")[0], row["id"]
                if state not in PENDING:
                    break
        if len(rows) < 100 or (latest and latest[0] not in PENDING):
            break
    else:
        raise ValueError("Too many comments after this request. Check the issue directly.")
    if not latest:
        return None
    state, text, cid = latest
    if state != previous:
        label = "Run on Harbor · Full" if tier == "full" else "Run on Harbor"
        _, newline, detail = text.partition("\n")
        print(f"{label} · {state}{newline}{detail}")
        print(f"https://github.com/{PROJECT}/issues/{issue}#issuecomment-{cid}", flush=True)
    return state


def status(client, args):
    deadline = client.deadline = time.monotonic() + args.timeout
    original = client.api(f"{ISSUES}/comments/{args.request}")
    _check_comment(original, args.issue)
    if original["id"] != args.request or original["updated_at"] != original["created_at"]:
        raise ValueError("Use the original, unedited request comment ID.")
    _, branch, _, head, tier = parse_request(original["body"])
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    since = (datetime.strptime(original["created_at"], stamp) - timedelta(seconds=1)).strftime(stamp)
    previous = None
    while True:
        result = _result(client, args.issue, args.request, since, tier, previous=previous)
        if result in FINAL:
            if result == "declined":
                print(f"Keep {branch} at {head}. Check the reason and refresh dev before a later preview. "
                      "Nothing is queued.")
            return 0 if result == "completed" else 1
        if not args.wait:
            if not result:
                print("No matching result yet. Check the issue and workflow before submitting again.")
            return 0
        if result:
            previous = result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError(WAIT_TIMEOUT)
        time.sleep(min(15, remaining))


def _number(digits):
    def parse(value):
        if not re.fullmatch(rf"[1-9][0-9]{{0,{digits-1}}}", value):
            raise argparse.ArgumentTypeError(f"Expected a positive number of up to {digits} digits.")
        return int(value)
    return parse


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hack-af harbor", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    intro_option(commands.add_parser("quota", help="Estimate capacity without reserving a run", allow_abbrev=False))
    for name, description in (("plan", "Check HEAD offline and preview the exact comment"),
                              ("submit", "Check GitHub and post one request with --confirm"),
                              ("status", "Read the Actions reply to a request")):
        sub = commands.add_parser(name, help=description, allow_abbrev=False)
        sub.add_argument("--issue", type=_number(9), default=SPONSOR_ISSUE, choices=[SPONSOR_ISSUE],
                         help=f"Run on Harbor issue in {PROJECT} (default {SPONSOR_ISSUE})")
        if name == "status":
            sub.add_argument("--request", required=True, type=_number(20), help="Original issue comment ID")
            sub.add_argument("--wait", action="store_true", help="Poll through queued and running until a final reply")
            sub.add_argument("--timeout", type=_number(5), default=600, help="Wait budget in seconds (default 600)")
        else:
            sub.add_argument("--tier", choices=("quick", "full"), default="quick",
                             help="Use 12 cases (quick, default) or 1,000 cases (full). "
                                  "Neither requires a PR or prior run.")
            sub.add_argument("--repo", help="OWNER/hack-af (default origin)")
            sub.add_argument("--branch", help="Remote topic branch (default current branch)")
            sub.add_argument("--base", help="Full dev SHA (default official origin/dev or upstream/dev)")
            sub.add_argument("--public-credit", action="store_true", help="Allow public Quick attribution")
            sub.add_argument("--archive-code", action="store_true", help="Allow permanent Quick patch archival")
            if name == "submit":
                sub.add_argument("--confirm", required=True, action="store_true",
                                 help="Share the request and authorize project-funded evaluation")
    args = parser.parse_args(argv)
    try:
        if args.action == "quota":
            estimate = estimate_quota()
            print(json.dumps(estimate, indent=2))
            return int(estimate["status"] == "unknown")
        if args.action == "status":
            return status(GitHub(), args)
        body = plan(args)
        if args.action == "submit":
            submit(GitHub(), args.issue, body)
        else:
            tier = " --tier full" if args.tier == "full" else ""
            options = (" --public-credit" if args.public_credit else "") + (" --archive-code" if args.archive_code else "")
            print(f"Offline preview only. Review the comment before using hack-af harbor submit{tier}{options} --confirm "
                  "with the same repository, branch and base options.")
        return 0
    except ValueError as error:
        print(f"Run on Harbor failed. {error}", file=sys.stderr)
    except (KeyError, TypeError, AttributeError, OSError, subprocess.SubprocessError, http.client.HTTPException):
        print("Could not verify Git or GitHub. Check your checkout, network and permissions.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
