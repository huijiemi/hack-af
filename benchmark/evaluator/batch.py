"""Trusted scoring image entry point. Input files are data only."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory

from .cases import digest
from .scoring import score_prediction
from .validator import validate_structure, write_backbone


def _score(folder, reference, sequence, run, binary):
    if run["status"] != "ok":
        return {**run, "score": 0.0, "tm_free": None}
    prediction = folder / run["file"]
    if run["sequence"] == sequence:
        result = score_prediction(prediction, reference, sequence, binary)
    else:
        # Validate altered inputs under their own sequence before comparing by position.
        try:
            atoms = validate_structure(prediction, run["sequence"])
        except ValueError as exc:
            result = {"status": "invalid_control", "error": str(exc), "score": 0.0, "tm_free": None}
        else:
            with TemporaryDirectory() as tmp:
                normalized = Path(tmp) / "control.pdb"
                write_backbone(normalized, sequence, atoms)
                result = score_prediction(normalized, reference, sequence, binary)
    return {"runtime_sec": run["runtime_sec"], **result}


def grade(folder: Path, binary: str = "TMalign") -> dict:
    request = json.loads((folder / "request.json").read_text())
    results = []
    for item in request["cases"]:
        reference = folder / item["reference"]
        if digest(reference) != item["sha256"]:
            raise RuntimeError("Reference changed during evaluation")
        sequence = item["sequence"]
        # Even if prediction failed, a bad reference must invalidate the trial.
        validate_structure(reference, sequence)
        runs = item["runs"]
        result = _score(folder, reference, sequence, runs["original"], binary)
        row = {"id": item["id"], "length": len(sequence), **result}
        if "shuffle" in runs:
            row["controls"] = {
                key: _score(folder, reference, sequence, runs[key], binary)
                for key in ("shuffle", "replace")
            }
            row["delta_sequence"] = result["score"] - row["controls"]["shuffle"]["score"]
        results.append(row)
    if not results:
        raise RuntimeError("Cannot grade an empty split")
    counts = Counter(r["status"] for r in results)
    reward = statistics.fmean(r["score"] for r in results)
    report = {
        **request["metadata"],
        "reward": reward, "mean_tm_fixed": reward,
        "mean_tm_free": statistics.fmean(r["tm_free"] or 0.0 for r in results),
        "total_cases": len(results), "successful_cases": counts["ok"],
        "status_counts": dict(counts),
        "median_runtime_sec": statistics.median(r["runtime_sec"] for r in results),
        "whitebox_review": "rejected" if request["violations"] else "pending",
    }
    if "controls" in results[0]:
        report["mean_delta_sequence"] = statistics.fmean(r["delta_sequence"] for r in results)
    return {"report": report, "results": results, "violations": request["violations"]}


if __name__ == "__main__":
    print(json.dumps(grade(Path(sys.argv[1])), allow_nan=False))
