"""Read a trusted, frozen split without materializing the development database."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_sequence(sequence: str) -> str:
    if not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]{50,250}", sequence):
        raise ValueError("Expected 50–250 standard amino acids")
    return sequence


@dataclass(frozen=True)
class Case:
    id: str
    sequence: str
    reference: Path
    sha256: str


def single(fasta: Path, reference: Path) -> Case:
    lines = fasta.read_text(encoding="ascii").strip().splitlines()
    if not lines or not lines[0].startswith(">"):
        raise ValueError("Expected one FASTA record")
    sequence = check_sequence("".join(s.strip() for s in lines[1:]).upper())
    return Case("target", sequence, reference, digest(reference))


def read_split(root: Path, *, development_limit: int | None = None) -> tuple[dict, list[Case]]:
    """Full hidden/reserve integrity check, or a bounded dev sample for quick feedback."""
    root = root.resolve(strict=True)
    meta = json.loads((root / "metadata.json").read_text())
    index = root / "index.sqlite"
    if development_limit is None:
        if meta["split"] not in {"hidden", "reserve"}:
            raise ValueError("Official evaluation requires a hidden or reserve split")
        if digest(index) != meta["index_sha256"]:
            raise RuntimeError("Index checksum mismatch")
    elif development_limit <= 0 or meta["split"] != "development":
        raise ValueError("Development samples require a development split and positive limit")
    cases = []
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = db.execute("SELECT id,sequence,reference,sha256 FROM cases ORDER BY id LIMIT ?",
                          (development_limit or -1,))
        for name, seq, relpath, expected in rows:
            path = (root / relpath).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > 2 << 20:
                raise ValueError("Invalid reference path or size")
            if digest(path) != expected:
                raise RuntimeError(f"Reference checksum mismatch for {name}")
            cases.append(Case(name, check_sequence(seq), path, expected))
    if not cases or len(cases) != min(meta["count"], development_limit or meta["count"]):
        raise RuntimeError("Empty or incomplete dataset")
    return meta, cases
