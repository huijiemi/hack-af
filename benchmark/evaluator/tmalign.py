"""TM-align subprocess boundary, pinned to the C++ -outfmt 2 interface."""

import subprocess
from pathlib import Path


def _parse_score(output: str, length: int, fixed: bool) -> float:
    try:
        lines = output.strip().splitlines()
        if lines and lines[-1].startswith("Total CPU time is "):
            lines.pop()
        header, row = lines
        record = dict(zip(header.split("\t"), row.split("\t"), strict=True))
        if int(record["L1"]) != length or int(record["L2"]) != length:
            raise ValueError("chain lengths do not match the input sequence")
        aligned = int(record["Lali"])
        if not 0 < aligned <= length or (fixed and aligned != length):
            raise ValueError("unexpected number of aligned residues")
        score = float(record["TM2"])  # normalized to the second (reference) structure
        if not 0 <= score <= 1:
            raise ValueError("invalid reference-normalized TM-score")
        return score
    except (KeyError, ValueError) as exc:
        raise RuntimeError(f"malformed TM-align result: {exc}") from exc


def tm_score(prediction: Path, reference: Path, length: int, binary: str, *, fixed: bool) -> float:
    args = [binary, str(prediction), str(reference)]
    if fixed:
        args.extend(["-byresi", "1"])
    args.extend(["-outfmt", "2"])
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, check=True,
            stdin=subprocess.DEVNULL, timeout=30,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise RuntimeError(f"TM-align failed: {exc}") from exc
    return _parse_score(result.stdout, length, fixed)
