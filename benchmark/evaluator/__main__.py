"""Command line entry points for organizers."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .cases import read_split, single
from .contest import RUNNER, SCORER, evaluate
from .scoring import score_prediction
from .submission import freeze_submission


def main():
    parser = argparse.ArgumentParser(prog="python -m evaluator")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="Static eligibility checks, no execution")
    audit.add_argument("--submission", type=Path, required=True)
    score = commands.add_parser("score", help="Score an existing PDB locally, no submission code")
    score.add_argument("--sequence", type=Path, required=True)
    score.add_argument("--reference", type=Path, required=True)
    score.add_argument("--prediction", type=Path, required=True)
    score.add_argument("--binary", default="TMalign")
    run = commands.add_parser("evaluate", help="Evaluate a frozen submission in Docker")
    run.add_argument("--submission", type=Path, required=True)
    src = run.add_mutually_exclusive_group(required=True)
    src.add_argument("--dataset", type=Path)
    src.add_argument("--sequence", type=Path)
    run.add_argument("--reference", type=Path)
    run.add_argument("--out", type=Path, default=Path("reports/latest"))
    run.add_argument("--runner-image", default=RUNNER, help="Organizer-pinned image ID or tag")
    run.add_argument("--scorer-image", default=SCORER, help="Organizer-pinned image ID or tag")
    run.add_argument("--controls", action="store_true", help="Also score shuffled and replaced inputs")
    args = parser.parse_args()
    if args.command == "audit":
        with TemporaryDirectory() as tmp:
            result = {"submission_sha256": freeze_submission(args.submission, Path(tmp) / "src"),
                      "whitebox_review": "pending"}
    elif args.command == "score":
        case = single(args.sequence, args.reference)
        result = score_prediction(args.prediction, case.reference, case.sequence, args.binary)
    else:
        if bool(args.sequence) != bool(args.reference):
            parser.error("--sequence and --reference must be provided together")
        if args.dataset:
            meta, cases = read_split(args.dataset)
        else:
            case = single(args.sequence, args.reference)
            meta, cases = {"version": case.sha256, "split": "single"}, [case]
        if (args.out / "reward.txt").exists() or (args.out / "reward.json").exists():
            parser.error("Choose a fresh output directory with --out")
        result = evaluate(args.submission, meta, cases, args.out, controls=args.controls,
                          image=args.runner_image, scorer=args.scorer_image)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
