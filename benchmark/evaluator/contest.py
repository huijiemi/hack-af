"""Host-side coordinator shared by Harbor and the standalone Docker CLI."""
from __future__ import annotations

import json
import math
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory

from .cases import Case
from .runner import run_prediction
from .submission import freeze_submission

SCORER = "af-contest-scorer:local"
RUNNER = "af-contest-runner:local"


def _inputs(sequence: str, controls: bool, seed: int):
    yield "original", sequence
    if controls:
        rng = random.Random(seed)
        letters = list(sequence)
        rng.shuffle(letters)
        yield "shuffle", "".join(letters)
        yield "replace", "".join(rng.choices("ACDEFGHIKLMNPQRSTVWY", k=len(letters)))


def prepare(work: Path, submission: Path, meta: dict, cases: list[Case], *,
            image: str = RUNNER, timeout: int = 120, seed: int = 42,
            controls: bool = False) -> Path:
    """Keep submission outside the directory transferred to the scoring environment."""
    batch = work / "batch"
    batch.mkdir()
    frozen = work / "frozen"
    violations = []
    try:
        sha = freeze_submission(submission, frozen)
    except ValueError as exc:
        sha = None
        violations.append(str(exc))
    metadata = {
        "dataset_version": meta["version"], "split": meta["split"],
        "index_sha256": meta.get("index_sha256"), "submission_sha256": sha,
        "evaluator_version": "0.1.0", "runner_image": image, "seed": seed,
        "timeout_sec": timeout,
    }
    items = []
    for i, case in enumerate(cases):
        reference = f"{i}-ref.pdb"
        (batch / reference).write_bytes(case.reference.read_bytes())
        runs = {}
        for label, seq in _inputs(case.sequence, controls, seed):
            file = f"{i}-{label}.pdb"
            if violations:
                run = {"status": "submission_error", "runtime_sec": 0.0}
            else:
                run = run_prediction(frozen, seq, batch / file, image=image, seed=seed, timeout=timeout)
            runs[label] = {"file": file, "sequence": seq, **run}
        items.append({"id": case.id, "sequence": case.sequence, "reference": reference,
                      "sha256": case.sha256, "runs": runs})
    (batch / "request.json").write_text(json.dumps(
        {"metadata": metadata, "violations": violations, "cases": items}, allow_nan=False))
    batch.chmod(0o755)
    for file in batch.iterdir():
        file.chmod(0o644)
    return batch


def save_result(result: dict, out: Path, expected: int) -> dict:
    report = result["report"]
    reward = report["reward"]
    if not 0 <= reward <= 1 or len(result["results"]) != expected or expected <= 0:
        raise RuntimeError("Incomplete or invalid scorer response")
    if not math.isclose(reward, math.fsum(r["score"] for r in result["results"]) / expected):
        raise RuntimeError("Incorrect aggregate reward")
    out.mkdir(parents=True, exist_ok=True)
    if out.is_symlink() or (out / "reward.txt").exists() or (out / "reward.json").exists():
        raise FileExistsError(f"Refusing to overwrite an existing result in {out}")
    # Never follow stale files/links in Harbor's log mount. Publish reward last.
    files = {
        "report.json": json.dumps(report, indent=2, allow_nan=False),
        "violations.json": json.dumps(result["violations"]),
        "cases.jsonl": "\n".join(json.dumps(r, allow_nan=False) for r in result["results"]),
        "submission.sha256": report["submission_sha256"] or "rejected",
        "reward.txt": str(reward),
    }
    for name, content in files.items():
        with (out / name).open("x", encoding="utf-8") as stream:
            stream.write(content + "\n")
    return report


def evaluate(submission: Path, meta: dict, cases: list[Case], out: Path, *,
             scorer: str = SCORER, **options) -> dict:
    for image in (options.get("image", RUNNER), scorer):
        if not image or image.startswith("-") or any(c.isspace() for c in image):
            raise ValueError("Invalid Docker image reference")
    with TemporaryDirectory(prefix="af-contest-") as tmp:
        batch = prepare(Path(tmp), submission, meta, cases, **options)
        cmd = [
            "docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
            "--memory=2g", "--pids-limit=64", "--tmpfs=/tmp:rw,noexec,size=128m",
            "--mount", f"type=bind,source={batch},target=/batch,readonly",
            scorer, "sh", "/tests/test.sh",
        ]
        response = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=120 + 90 * len(cases))
        result = json.loads(response.stdout)
        result["report"]["scorer_image"] = scorer
        return save_result(result, out, len(cases))
