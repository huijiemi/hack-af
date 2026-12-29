"""Build dev history from the merged source, verified Full reports and the Actions ledger."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import history, lineage, promotion_reports, promotions, publish_promotions, revisions

# The original Full baseline predates required PR comparisons. Earlier history stays intact.
BASELINE = "d85b1065d9dfb53b1c4c43c8c7380ede51db0224"
DATA = "refs/remotes/origin/leaderboard-data"


def _paths(oid):
    return (history.LEDGER / f"{oid}.{promotions.FULL}.json", promotions.LEDGER / f"{oid}.json")


def _restore(repo, root, verify):
    """Never check out the data branch. Only materialize bounded pairs from a trusted tree."""
    ref = revisions._git(repo, "for-each-ref", "--format=%(objectname) %(refname)", DATA).splitlines()
    if not ref:
        return None, set()
    if len(ref) != 1 or ref[0].split()[1].decode() != DATA:
        raise ValueError("Ambiguous leaderboard data ref")
    head = revisions.commit(repo, DATA)
    entries = history._entries(repo, head)
    names = revisions._git(repo, "ls-tree", "-rz", "--name-only", head).split(b"\0")[:-1]
    archived = {oid for oid, tier in entries if tier == "promotion"}
    if set(names) != {p.as_posix().encode() for oid in archived for p in _paths(oid)}:
        raise ValueError("Unexpected leaderboard data tree")
    if not archived:
        if revisions.parents(repo, head):
            raise ValueError("Expected an empty initialization commit")
        return head, archived
    verify(head)
    for oid in archived:
        for name, tier in zip(_paths(oid), (promotions.FULL, "promotion")):
            dest = root / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(revisions._git(repo, "cat-file", "blob", entries[oid, tier]))
    return head, archived


def _changes(repo, tip):
    """Match compare.yml's submission tree test on each first-parent merge, in order."""
    if BASELINE not in lineage.first_parent(repo, None, tip):
        raise ValueError("Missing the dev Full baseline")
    raw = revisions._git(repo, "log", "--first-parent", "--reverse", "--format=%H",
                         f"{BASELINE}..{tip}", "--", "submission")
    for oid in raw.decode("ascii").splitlines():
        row = lineage.metadata(repo, oid)
        if len(row["parents"]) != 2 or not row["prs"]:
            raise ValueError(f"Missing predictor merge or PR attribution for {oid}")
        # A merge's own subject comes before any PR numbers on the topic branch.
        yield oid, row["prs"][0], row["parents"]


def build(repo, tip, *, fetch=promotion_reports.fetch, verify=publish_promotions.verify_head):
    """Recover all missing pairs. Publish nothing until the combined history passes the full audit."""
    tip = revisions.commit(repo, tip)
    committed = history._entries(repo, tip)
    files = {}
    with TemporaryDirectory() as temp:
        root = Path(temp) / "pairs"
        root.mkdir()
        expected, archived = _restore(repo, root, verify)
        for oid, number, parents in _changes(repo, tip):
            if (oid, "promotion") in committed or oid in archived:
                continue
            print(f"Verifying merged predictor #{number} at {oid}", flush=True)
            raw, run, attempt = fetch(number, oid, parents)
            report = Path(temp) / "comparison.json"
            report.write_bytes(raw)
            result = promotions.record(repo, report, oid, number, run, attempt, tip=tip, out=root)
            for path in _paths(oid):
                files[path.as_posix()] = (root / path).read_bytes().decode("utf-8")
            print(f"Full #{number} · {run}/{attempt} · {result['score']:.7f} ({result['delta']:+.7f})")
        data = history.build(repo, tip, extra_receipts=root)
    return data, {"tip": tip, "expected": expected, "files": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    repo = Path.cwd()
    tip = revisions.commit(repo, "HEAD")
    if (os.getenv("GITHUB_REPOSITORY") != "zhoubay/hack-af" or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("GITHUB_REF") != "refs/heads/dev" or os.getenv("GITHUB_REF_PROTECTED") != "true"
            or tip != os.getenv("GITHUB_SHA")):
        raise ValueError("Expected a protected dev workflow checkout")
    data, bundle = build(repo, tip)
    history.export(data, repo / "build/history")
    if bundle["files"]:
        raw = json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode()
        with args.bundle.open("xb") as output:
            output.write(raw)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("digest=" + sha256(raw).hexdigest(), file=output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cannot publish leaderboard: {exc}")
