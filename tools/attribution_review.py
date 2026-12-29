"""Look for Quick sources in a PR's changes. Read trusted records and Git objects only."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import combination_review, experiment_archive, quick_experiments
from tools.attempts import require
from tools.cloud_client import PROJECT, SPONSOR_ISSUE
from tools.improve_contract import _oid

URL = f"https://github.com/{PROJECT}"
THREAD = f"{URL}/issues/{SPONSOR_ISSUE}#issuecomment-"


def _fingerprint(path, kind, token):
    return sha256(f"quick-edits-v1\0{path}\0{kind}\0".encode() + token).hexdigest()


def _lines(raw):
    # Ignore indentation, comments and short boilerplate. Keep literals and operators.
    return {line: n for n, raw_line in enumerate(raw.splitlines(), 1)
            if len(line := raw_line.strip()) >= 12 and not line.startswith(b"#")}


def _changes(repo, base, candidate):
    """Changes against this version's own baseline, including constraints removed by rewrites."""
    require(_oid(base) and _oid(candidate), "Use full commit IDs")
    before, after = [experiment_archive._files(repo, oid) for oid in (base, candidate)]
    paths = [p for p in before.keys() | after.keys()
             if p.endswith(".py") and before.get(p) != after.get(p)]
    index = combination_review._index({d[p] for d in (before, after) for p in paths if p in d})
    changes, functions = {}, {}
    for path in paths:
        old, new = [index[sha256(d[path]).hexdigest()] if path in d else {} for d in (before, after)]
        if old is not None and new is not None:
            for name in old.keys() | new.keys():
                if old.get(name) != new.get(name):
                    functions[_fingerprint(path, "function", name.encode())] = path, name
        a, b = [_lines(d.get(path, b"")) for d in (before, after)]
        for kind, left, right in (("removed", a, b), ("added", b, a)):
            for line in left.keys() - right.keys():
                changes[_fingerprint(path, kind, line)] = path, kind, left[line]
    return before, changes, functions


def fingerprints(repo, base, head):
    """Bound the index deterministically. Discovery never needs a checkout of the original fork."""
    _, changes, functions = _changes(repo, base, head)
    return sorted(changes.keys() | functions.keys())[:quick_experiments.MAX_FINGERPRINTS]


def _cases(base, row, scores):
    if not scores or not row["cases"] or base != row["base_commit"]:
        return ""
    pairs = list(zip(row["cases"], scores["cases"]))
    if len(pairs) != len(row["cases"]) or any(a[k] != b[k] for a, b in pairs
            for k in ("id", "base_score", "base_status")):
        return ""
    same = sum(all(a[k] == b[k] for k in ("candidate_score", "candidate_status")) for a, b in pairs)
    return (f" Matching candidate scores and statuses on {same}/{len(pairs)} cases with identical "
            "baseline outcomes. Environments may differ.")


def _evidence(before, base, candidate, common, functions):
    links = []
    for path, kind, n in sorted(common)[:4]:
        oid = base if kind == "removed" else candidate
        links.append(f"[{kind} `{path}:{n}`]({URL}/blob/{oid}/{path}#L{n})")
    names = sorted({name for _, name in functions if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,79}", name)})
    if names:
        links.append("functions changed by both " + ", ".join(f"`{name}()`" for name in names[:8]))
    rules = json.loads(before.get("rules/catalog.json", b'{"rules":[]}'))["rules"]
    ids = [r["id"] for r in rules if re.fullmatch(r"R[0-9]{3,6}", r["id"])
           and any(name in r["code"].get(path.removeprefix("submission/"), []) for path, name in functions)]
    if ids:
        links.append("baseline rules " + ", ".join(ids[:8]))
    return ", ".join(links)


def _scan(repo, base, candidate, scores):
    lines = ["", "### Quick sources to review", "",
             "These are shared Python edits relative to each version's own base. "
             "Inspect the final code and confirm adoption and consent separately. "
             "Neither overlap nor score agreement grants credit.", ""]
    total = hits = 0
    for row in quick_experiments.reviewed():
        if total == 0:
            before, changes, functions = _changes(repo, base, candidate)
        total += 1
        source = set(row["fingerprints"])
        common = [changes[k] for k in changes.keys() & source]
        if not common:
            continue  # Function names and scores alone never create a hint.
        hits += 1
        if hits > 25:
            continue  # Bound the Actions summary even when many requests repeat a change.
        shared = [functions[k] for k in functions.keys() & source]
        detail = _evidence(before, base, candidate, common, shared)
        qid = row["id"]
        lines.append(f"- [{qid}]({THREAD}{qid[1:]}) ([receipt]({THREAD}{row['result']})) · {detail}."
                     + _cases(base, row, scores))
    if not total:
        return ""
    lines.append(f"\n**Requests checked** {total} · **Possible overlaps** {hits} (up to 25 shown). "
                 "The bounded index can miss rewrites. Check citations manually.\n")
    return "\n".join(lines)


def summary(repo, base, candidate, scores=None):
    """Append to the trusted comparison summary without changing any promotion decision."""
    try:
        return _scan(repo, base, candidate, scores)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return "\nQuick source search unavailable. Review the sources manually.\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--base", required=True, help="Full PR base SHA")
    parser.add_argument("--candidate", required=True, help="Full proposed merge SHA")
    args = parser.parse_args()
    print(summary(args.repo, args.base, args.candidate) or "No reviewed Quick requests.")
