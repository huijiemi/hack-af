"""Audit the bootstrap snapshot and reproduce its source statistics offline."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmark"), str(ROOT)]
from evaluator.cases import digest
from evaluator.package import pack
from tools.verify_counts import verify


def verify_v0():
    manifest = json.loads((ROOT / "records/v0.json").read_text())
    source = ROOT / "submission"
    with TemporaryDirectory() as tmp:
        receipt = pack(source, Path(tmp) / "v0.zip")
    if (receipt["submission_sha256"] != manifest["submission_sha256"]
            or receipt["archive_sha256"] != manifest["archive_sha256"]
            or any(digest(source / name) != sha for name, sha in manifest["files"].items())):
        raise ValueError("V0 fingerprint mismatch. Run this from an unmodified V0 checkout.")
    return {**receipt, "counts": verify()}


if __name__ == "__main__":
    print(json.dumps(verify_v0(), indent=2))
