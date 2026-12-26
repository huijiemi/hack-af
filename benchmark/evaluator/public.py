"""Check a submission on development data with the official Docker evaluation path."""
import argparse
import json
from pathlib import Path
import sqlite3
import subprocess

from . import contest
from .cases import Case, digest, read_split


def development_sample(dev: Path, limit: int) -> tuple[dict, list[Case]]:
    """Verify the development index before opening it, then check sampled structures."""
    if not 1 <= limit < 2**63:
        raise ValueError("--limit must be a positive 64-bit integer")
    meta_path, index = dev / "metadata.json", dev / "index.sqlite"
    if meta_path.is_symlink() or index.is_symlink():
        raise ValueError("Expected regular development metadata and index files")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("split") != "development":
        raise ValueError("--dev must point to a development split")
    if (not isinstance(meta.get("version"), str) or not meta["version"]
            or type(meta.get("count")) is not int or meta["count"] <= 0):
        raise ValueError("Missing or invalid development dataset version or count")
    if digest(index) != meta.get("index_sha256"):
        raise ValueError("Development index checksum mismatch")
    loaded, cases = read_split(dev, development_limit=limit)
    if loaded != meta:
        raise RuntimeError("Development metadata changed during verification")
    return loaded, cases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Exit 0 if all cases are valid, 1 for a rejected submission or failed cases, "
        "2 for a configuration or infrastructure error."))
    parser.add_argument("--dev", type=Path, required=True, help="verified development split")
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=3, help="first N cases by ID (default 3)")
    parser.add_argument("--out", type=Path, required=True, help="new or empty report directory")
    parser.add_argument("--runner-image", default=contest.RUNNER)
    parser.add_argument("--scorer-image", default=contest.SCORER)
    args = parser.parse_args(argv)
    try:
        for image in (args.runner_image, args.scorer_image):
            if not image or image.startswith("-") or any(c.isspace() for c in image):
                raise ValueError("Invalid Docker image reference")
        if not args.submission.is_dir() or args.submission.is_symlink():
            raise ValueError("--submission must point to a regular directory")
        out = args.out.resolve()
        if (args.out.is_symlink() or (out.exists() and any(out.iterdir()))
                or out.is_relative_to(args.submission.resolve())
                or out.is_relative_to(args.dev.resolve())):
            raise ValueError("Use a fresh --out directory outside the submission and dataset")
        meta, cases = development_sample(args.dev, args.limit)
        report = contest.evaluate(args.submission, meta, cases, args.out,
                                  image=args.runner_image, scorer=args.scorer_image)
    except (ValueError, RuntimeError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps({**report, "scorer_image": args.scorer_image, "out": str(args.out)},
                     indent=2, allow_nan=False))
    if report["whitebox_review"] == "rejected" or report["successful_cases"] != len(cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
