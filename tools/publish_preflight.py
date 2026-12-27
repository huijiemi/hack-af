"""Check GitHub reads and the pinned main for --auto-pr, without attempting writes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import improve_publish as publish

UPSTREAM = "zhoubay/hack-af"
SHA = re.compile("[a-f0-9]{40}")


def _local_main(repo, name):
    if name == "main":
        ref = "refs/heads/main"
    elif re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/main", name):
        ref = "refs/remotes/" + name
    else:
        raise ValueError
    oid = publish._git(repo, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
    if not SHA.fullmatch(oid):
        raise ValueError
    return oid


def _repository(data, expected):
    return (data["full_name"].lower() == expected.lower()
            and type(data["private"]) is bool
            and data["archived"] is False and data["disabled"] is False)


def inspect(repo, *, main="origin/main", base=None, client=None):
    """Only return known labels, booleans and validated commit IDs. No host paths or user data."""
    result = {
        "status": "blocked", "upstream": UPSTREAM, "local_main": None, "remote_main": None,
        "identity_read": False, "upstream_read": False, "main_matches": None,
        "pull_requests_read": False, "target": None, "account_push_role": None,
        "branch_write": "unverified", "pull_request_write": "unverified",
        "fork_creation": "unverified",
    }

    def stop(reason):
        return dict(result, reason=reason)

    step = "local_main"
    try:
        local = result["local_main"] = _local_main(repo, main)
        if base is not None and base != local:
            return stop("requested_base_differs_from_local_main")

        # Use the same auth and API transport as the publisher, never its write paths.
        if client is None:
            try:
                client = publish.GitHub()
            except publish.PublishError:
                return stop("missing_GH_TOKEN_or_GITHUB_TOKEN")

        step = "identity"
        login = client.api("user")["login"]
        if not re.fullmatch(publish._LOGIN, login):
            return stop("invalid_identity")
        result["identity_read"] = True

        step = "upstream"
        upstream = client.api("repos/" + UPSTREAM)
        if not _repository(upstream, UPSTREAM):
            return stop("upstream_mismatch_or_inactive")
        result["upstream_read"] = True
        step = "remote_main"
        remote = result["remote_main"] = publish._tip(client, UPSTREAM, "main")
        result["main_matches"] = local == remote
        if local != remote:
            return stop("stale_local_main")

        step = "pull_requests"
        if not isinstance(client.api(f"repos/{UPSTREAM}/pulls?base=main&per_page=1"), list):
            return stop("invalid_pull_list")
        result["pull_requests_read"] = True

        owner, name = UPSTREAM.split("/")
        if login.lower() == owner.lower():
            target = upstream
            result.update(target="upstream", fork_creation="unneeded")
        else:
            step = "fork"
            result["target"] = "personal_fork"
            fork = f"{login}/{name}"
            target = client.api("repos/" + fork, missing=True)
            if target is None:
                if upstream.get("allow_forking") is False:
                    result["fork_creation"] = "disabled"
                return stop("fork_missing_or_inaccessible")
            if not _repository(target, fork) or target["private"] is not upstream["private"]:
                return stop("fork_mismatch_or_inactive")
            publish._validate_fork(target, fork, UPSTREAM)
            result["fork_creation"] = "unneeded"

        # The account role does not prove the token may push, or that a ruleset permits it.
        step = "target_role"
        role = target.get("permissions", {}).get("push")
        if type(role) is not bool:
            return stop("unknown_push_role")
        result["account_push_role"] = role
        if not role:
            return stop("missing_push_role")
        result["status"] = "read_checks_passed"
        return result
    except publish.PublishError as exc:
        code = re.search(r"HTTP ([345][0-9]{2})\.", str(exc))
        if code:
            result["http_status"] = int(code[1])
        return stop(step + "_check_failed")
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        return stop(step + "_invalid")


def main():
    parser = argparse.ArgumentParser(prog="hack-af preflight", description=__doc__)
    parser.add_argument("--main", default="origin/main",
                        help="Local main or a previously fetched remote/main, e.g. upstream/main")
    parser.add_argument("--base", help="Require this exact main commit (40 lowercase hex digits)")
    args = parser.parse_args()
    report = inspect(ROOT, main=args.main, base=args.base)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "read_checks_passed" else 1


if __name__ == "__main__":
    sys.exit(main())
