"""Append a digest-bound batch of Full receipts on the protected dev workflow."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import paired

REPO = "zhoubay/hack-af"
BRANCH = "leaderboard-data"
BOT = "github-actions[bot]"
SHA = r"[0-9a-f]{40}"
MUTATION = """mutation($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) {
    commit { oid }
    ref { prefix name repository { nameWithOwner } }
  }
}"""


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _run(*args, data=b""):
    # Neither REST responses nor gh error bodies belong in public Actions logs.
    try:
        return subprocess.check_output(args, input=data, stderr=subprocess.PIPE, timeout=90).decode().strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError("Leaderboard archive request failed. Check the branch before retrying.") from None


def verify_head(sha: str) -> None:
    """The initial empty root is the only exception, handled by the caller."""
    _require(paired._matches(SHA, sha), "Invalid leaderboard archive commit")
    try:
        item = json.loads(_run("gh", "api", f"repos/{REPO}/commits/{sha}"))
        if (item["sha"] == sha and item["author"]["login"] == BOT
                and item["commit"]["verification"]["verified"] is True):
            return
    except (KeyError, TypeError, json.JSONDecodeError):
        pass
    raise ValueError("Expected a verified GitHub Actions leaderboard commit")


def _bundle(path, tip):
    _require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 8 << 20,
             "Expected a bounded leaderboard bundle")
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == os.getenv("EXPECTED_DIGEST"), "Bundle digest mismatch")
    bundle = paired._json(raw.decode("utf-8"))
    _require(isinstance(bundle, dict) and set(bundle) == {"tip", "expected", "files"}
             and bundle["tip"] == tip and isinstance(bundle["files"], dict)
             and (bundle["expected"] is None or paired._matches(SHA, bundle["expected"])),
             "Unexpected leaderboard snapshot")
    candidates, notes = set(), set()
    additions = []
    for name, text in bundle["files"].items():
        candidate = re.fullmatch(fr"records/evidence/({SHA})\.1000\.json", name)
        note = re.fullmatch(fr"records/promotions/({SHA})\.json", name)
        _require(candidate or note, "Unexpected receipt path")
        if candidate:
            candidates.add(candidate[1])
        else:
            notes.add(note[1])
        _require(isinstance(text, str) and 0 < len(text.encode()) <= 256 << 10
                 and isinstance(paired._json(text), dict), "Expected bounded JSON receipts")
        additions.append({"path": name, "contents": base64.b64encode(text.encode()).decode("ascii")})
    _require(candidates == notes, "Unpaired Full receipts")
    return bundle["expected"], additions


def _initialize():
    # An orphan root keeps the archive independent of dev. A concurrent creator
    # wins without a force push. The normal signed mutation appends the first pair.
    tree = _run("git", "mktree")
    root = _run("git", "-c", f"user.name={BOT}", "-c", f"user.email=41898282+{BOT}@users.noreply.github.com",
                "commit-tree", tree, "-m", "Initialize empty Full leaderboard archive")
    _require(paired._matches(SHA, root), "Unexpected archive root")
    _run("git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
         "push", f"https://github.com/{REPO}.git", f"{root}:refs/heads/{BRANCH}")
    return root


def publish(path):
    tip = os.getenv("GITHUB_SHA")
    _require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == REPO
             and os.getenv("GITHUB_REF") == "refs/heads/dev" and os.getenv("GITHUB_REF_PROTECTED") == "true"
             and os.getenv("GH_TOKEN") and paired._matches(SHA, tip), "Expected protected dev on GitHub Actions")
    _require(_run("git", "rev-parse", "HEAD") == tip, "Checkout does not match the tested snapshot")
    expected, additions = _bundle(path, tip)
    current = _run("gh", "api", f"repos/{REPO}/git/ref/heads/dev", "--jq", ".object.sha")
    _require(paired._matches(SHA, current), "Invalid dev reference")
    if current != tip or _run("git", "rev-parse", "refs/remotes/origin/dev") != tip:
        print("Skipped a superseded dev snapshot.")
        return
    if not additions:
        return
    local = _run("git", "for-each-ref", "--format=%(objectname)", f"refs/remotes/origin/{BRANCH}")
    _require((local or None) == expected, "Archive moved since verification")
    if expected is None:
        expected = _initialize()
    else:
        paths = _run("git", "ls-tree", "-rz", "--name-only", expected).split("\0")
        _require(not any(a["path"] in paths for a in additions), "Cannot replace an archived receipt")
    payload = {"branch": {"repositoryNameWithOwner": REPO, "branchName": BRANCH},
               "expectedHeadOid": expected, "fileChanges": {"additions": additions},
               "message": {"headline": f"Archive Full promotions through dev {tip[:12]}"}}
    raw = json.dumps({"query": MUTATION, "variables": {"input": payload}}).encode()
    result = json.loads(_run("gh", "api", "graphql", "--input", "-", data=raw))
    _require(not result.get("errors"), "GitHub rejected the archive update")
    update = result["data"]["createCommitOnBranch"]
    ref = update["ref"]
    _require(ref["prefix"] == "refs/heads/" and ref["name"] == BRANCH
             and ref["repository"]["nameWithOwner"] == REPO, "Unexpected archive destination")
    verify_head(update["commit"]["oid"])
    print(f"Archived {len(additions) // 2} Full promotions.")


if __name__ == "__main__":
    try:
        publish(Path(sys.argv[1]))
    except (IndexError, KeyError, TypeError, OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        sys.exit("Invalid leaderboard bundle or GitHub response")
    except ValueError as exc:
        sys.exit(str(exc))
