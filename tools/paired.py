"""Pair fresh development reports produced by the trusted AF-Contest evaluator."""
from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import fmean, median
import sys


_SETTINGS = ("split", "dataset_version", "index_sha256", "evaluator_version",
             "runner_image", "scorer_image", "seed", "timeout_sec")
_FAILURES = {"format_error", "geometry_error", "oom", "output_error", "runtime_error", "timeout"}
_DIGEST = r"[0-9a-f]{64}"
# median() adds the middle two values before halving for an even panel.
_MAX_RUNTIME = sys.float_info.max / 2


def _read(folder: Path, name: str) -> str:
    path = folder / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe evaluator file {name}")
    return path.read_text(encoding="utf-8")


def _unique_keys(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON key in evaluator output")
    return fields


def _finite(token):
    n = float(token)
    if not math.isfinite(n):
        raise ValueError("Non-finite number in evaluator output")
    return n


def _json(text: str):
    try:
        return json.loads(text, object_pairs_hook=_unique_keys, parse_float=_finite,
                          parse_constant=_finite)
    except RecursionError as exc:
        raise ValueError("Excessively nested evaluator output") from exc


def _matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _numeric(n, maximum=1):
    # JSON booleans compare equal to 0 and 1 in Python.
    return type(n) in (int, float) and 0 <= n <= maximum


def _settings(report):
    if not isinstance(report, dict) or report.get("split") != "development":
        raise ValueError("Only development reports can be compared")
    if not all(_matches(r"sha256:" + _DIGEST, report.get(key))
               for key in ("runner_image", "scorer_image")):
        raise ValueError("Use immutable runner and scorer image IDs")
    if (not _matches(_DIGEST, report.get("index_sha256"))
            or not all(isinstance(report.get(key), str) and report[key].strip()
                       for key in ("dataset_version", "evaluator_version"))
            or type(report.get("seed")) is not int or type(report.get("timeout_sec")) is not int
            or report["timeout_sec"] <= 0):
        raise ValueError("Missing or invalid development settings")
    return {key: report[key] for key in _SETTINGS}


def _cases(folder):
    rows = {}
    for line in _read(folder, "cases.jsonl").splitlines():
        row = _json(line)
        if (not isinstance(row, dict) or not _matches(r"[A-Za-z0-9][A-Za-z0-9_.-]*", row.get("id"))
                or row["id"] in rows or type(row.get("length")) is not int
                or not 50 <= row["length"] <= 250 or "controls" in row):
            raise ValueError("Expected unique development cases with lengths from 50 to 250")
        if (not _numeric(row.get("score")) or not _numeric(row.get("runtime_sec"), _MAX_RUNTIME)
                or "tm_free" not in row):
            raise ValueError("Invalid case metrics")
        status = row.get("status")
        if status == "ok":
            if not _numeric(row["tm_free"]):
                raise ValueError("Invalid diagnostic free TM-score")
        elif (not isinstance(status, str) or status not in _FAILURES
              or row["score"] != 0 or row["tm_free"] is not None):
            raise ValueError("Expected a known prediction failure with zero score")
        rows[row["id"]] = row
    if not rows:
        raise ValueError("Empty development run")
    return rows


def _load(folder: Path):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected an evaluator output directory")
    report = _json(_read(folder, "report.json"))
    settings = _settings(report)
    digest = report.get("submission_sha256")
    if (not _matches(_DIGEST, digest) or _read(folder, "submission.sha256").strip() != digest
            or _json(_read(folder, "violations.json")) != []
            or report.get("whitebox_review") != "pending"):
        raise ValueError("Expected a frozen submission that passed automated checks")
    rows = _cases(folder)
    counts = Counter(row["status"] for row in rows.values())
    ok = counts["ok"]
    if (type(report.get("total_cases")) is not int or report["total_cases"] != len(rows)
            or type(report.get("successful_cases")) is not int or report["successful_cases"] != ok
            or report.get("status_counts") != dict(counts)
            or any(type(v) is not int for v in report["status_counts"].values())):
        raise ValueError("Case counts disagree with the development report")
    reward = fmean(row["score"] for row in rows.values())
    free = fmean(row["tm_free"] or 0.0 for row in rows.values())
    runtime = median(row["runtime_sec"] for row in rows.values())
    saved = _json(_read(folder, "reward.txt"))
    if (not _numeric(saved) or saved != report.get("reward")
            or not _numeric(report.get("reward")) or not _numeric(report.get("mean_tm_fixed"))
            or not _numeric(report.get("mean_tm_free"))
            or not _numeric(report.get("median_runtime_sec"), _MAX_RUNTIME)
            or report["mean_tm_fixed"] != saved or report["median_runtime_sec"] != runtime
            or not math.isclose(saved, reward, rel_tol=0, abs_tol=1e-12)
            or not math.isclose(report["mean_tm_free"], free, rel_tol=0, abs_tol=1e-12)):
        raise ValueError("Aggregate metrics disagree with individual results")
    summary = {"submission_sha256": digest, "reward": reward, "successful_cases": ok,
               "valid_rate": ok / len(rows), "median_runtime_sec": runtime}
    return settings, summary, rows


def compare(base: Path, candidate: Path) -> dict:
    """Compare identical panels by ID. All deltas are candidate minus base."""
    settings, old, left = _load(base)
    other, new, right = _load(candidate)
    if settings != other:
        raise ValueError("Development settings differ between runs")
    if left.keys() != right.keys():
        raise ValueError("Development case IDs differ between runs")
    pairs = []
    regressions, recoveries = [], []
    for key in sorted(left):
        a, b = left[key], right[key]
        if a["length"] != b["length"]:
            raise ValueError("Development case lengths differ between runs")
        if a["status"] == "ok" and b["status"] != "ok":
            regressions.append(key)
        if a["status"] != "ok" and b["status"] == "ok":
            recoveries.append(key)
        pairs.append({"id": key, "length": a["length"], "base_status": a["status"],
                      "candidate_status": b["status"], "base_score": a["score"],
                      "candidate_score": b["score"], "delta": b["score"] - a["score"]})
    return {
        "settings": settings, "total_cases": len(pairs), "base": old, "candidate": new,
        "delta": {k: new[k] - old[k] for k in ("reward", "valid_rate", "median_runtime_sec")},
        "wins": sum(row["delta"] > 0 for row in pairs),
        "ties": sum(row["delta"] == 0 for row in pairs),
        "losses": sum(row["delta"] < 0 for row in pairs),
        "regressions": regressions, "recoveries": recoveries, "cases": pairs,
    }


def markdown(result: dict) -> str:
    """Render validated numbers only. Raw diagnostics may contain user text."""
    a, b, d = result["base"], result["candidate"], result["delta"]
    lines = [
        "## Public development comparison", "",
        "| Metric | Base | Candidate | Change |",
        "| --- | ---: | ---: | ---: |",
        f"| Mean fixed TM-score | {a['reward']:.6f} | {b['reward']:.6f} | {d['reward']:+.6f} |",
        f"| Valid rate | {a['valid_rate']:.2%} | {b['valid_rate']:.2%} | {d['valid_rate'] * 100:+.2f} pp |",
        f"| Median runtime (s) | {a['median_runtime_sec']:.3f} | {b['median_runtime_sec']:.3f} "
        f"| {d['median_runtime_sec']:+.3f} |", "",
        "| Paired cases | Higher score | Tied | Lower score | Newly invalid | Newly valid |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {result['total_cases']:d} | {result['wins']:d} | {result['ties']:d} "
        f"| {result['losses']:d} | {len(result['regressions'])} | {len(result['recoveries'])} |", "",
        "Failed predictions count as zero. Timing includes container overhead. "
        "Blind evaluation and eligibility review are separate.", "",
    ]
    return "\n".join(lines)
