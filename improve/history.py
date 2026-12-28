"""Query the offline development history. All revisions belong to the pinned first-parent line."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def add_queries(parser):
    query = parser.add_mutually_exclusive_group()
    query.add_argument("--rule", metavar="R005", help="Show changes and experiments for a rule ID")
    query.add_argument("--commit", metavar="SHA", help="Inspect one integrated revision")
    query.add_argument("--diff", nargs=2, metavar=("A", "B"), help="Compare registered rules at two revisions")
    query.add_argument("--experiments", nargs="?", type=int, const=0, metavar="PR",
                       help="Read unranked experiment notes, optionally for one PR")


def resolve(versions, ref):
    if not re.fullmatch(r"[0-9a-f]{7,40}", ref):
        raise ValueError("Provide at least seven lowercase commit digits")
    matches = [row for row in versions if row["commit"].startswith(ref)]
    if len(matches) != 1:
        raise ValueError("Unknown or ambiguous first-parent revision")
    return matches[0]


def patch(states, before, after):
    """Describe exact catalog and implementation changes without exporting old source files."""
    a = states[before["catalog"]] if before else {}
    b = states[after["catalog"]]
    return {key: {"before": a.get(key), "after": b.get(key)}
            for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)}


def select(data, args):
    versions = data["versions"]
    states = data["catalogs"]
    studies = data["experiments"]
    result = {"base_commit": data["base_commit"]}
    if args.experiments is not None:
        if args.experiments:
            studies = [row for row in studies if row["pr"] == args.experiments]
        if args.experiments and not studies:
            raise ValueError("No reviewed experiment for this PR at this baseline")
        return dict(result, experiments=studies)
    if args.diff:
        a, b = (resolve(versions, ref) for ref in args.diff)
        return dict(result, before=a, after=b, rule_patch=patch(states, a, b))
    if args.commit:
        row = resolve(versions, args.commit)
        old = resolve(versions, row["parent"]) if row["parent"] else None
        return dict(result, version=row, rule_patch=patch(states, old, row))
    if args.rule:
        if not re.fullmatch("R[0-9]{3,6}", args.rule):
            raise ValueError("Provide a rule ID such as R005")
        changes = []
        previous = None
        for row in versions:
            if any(args.rule in ids for ids in row["rules"].values()):
                changes.append(dict(row, change=patch(states, previous, row)[args.rule]))
            previous = row
        studies = [row for row in studies if args.rule in row["rules"]]
        if not changes and not studies:
            raise ValueError("Unknown rule")
        return dict(result, rule=args.rule, changes=changes, experiments=studies)
    index = [{key: study[key] for key in ("pr", "rules", "hypothesis", "ranked")} for study in studies]
    return dict(result, versions=versions, experiments=index)


def display(data, args):
    print(json.dumps(select(data, args), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_queries(parser)
    options = parser.parse_args()
    try:
        path = Path(__file__).resolve()
        raw = path.with_suffix(".json").read_bytes()
        manifest = json.loads(path.with_name("base.json").read_text())
        if hashlib.sha256(raw).hexdigest() != manifest["history_sha256"]:
            raise ValueError("History differs from the task manifest")
        study = json.loads(raw)
        if study["base_commit"] != manifest["base_commit"]:
            raise ValueError("Unexpected history baseline")
        display(study, options)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
