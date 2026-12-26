"""Reproduce the original V0 aggregate counts from the pinned public archive."""
from collections import Counter
from contextlib import closing
from hashlib import file_digest, sha256
import json
from math import dist
from pathlib import Path
import sqlite3
import tarfile


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "8cd455f7efde4ca6d6ebbfff3695ec48fbce45bb38d45a750667535b41d61d89"
INDEX = "422c7535b5dda03a312faab751d179df859d1d6778cfcd562f7a7f6f62ebdb6d"
ORDER = "34317a10ec1971f03920798cd62db77e1366a216a32e6c917f66904a08d67ab8"
TABLE = "70912a8e97802a515e50f4e575bffd6fae8ed7660280b4d42ebc109132a15b20"


def selection(db):
    """Replay the original development selection in explicit ID order."""
    groups = {99: [], 149: [], 250: []}
    for name, length in db.execute("SELECT id, length(sequence) FROM cases"):
        groups[next(bound for bound in groups if length <= bound)].append(name)
    # Original development quotas by length from the Phase 2 split report.
    eligible = []
    for names, keep in zip(groups.values(), (149, 256, 575)):
        names.sort(key=lambda name: sha256(f"42:{name}".encode("ascii")).digest())
        eligible.extend(names[-keep:])
    chosen = {}
    for name in sorted(eligible)[:420]:
        path, sequence, digest = db.execute(
            "SELECT reference, sequence, sha256 FROM cases WHERE id=?", (name,)).fetchone()
        chosen[path] = sequence, digest
    order = sha256("".join(path + "\n" for path in chosen).encode()).hexdigest()
    if len(chosen) != 420 or order != ORDER:
        raise ValueError("V0 sample order mismatch")
    return chosen


def accumulate(counts, centers, sequence, structure):
    # Implement the ordered classification in submission/RULES.md independently.
    coords = [tuple(float(line[q:q+8]) for q in (30, 38, 46))
              for line in structure.splitlines()
              if line.startswith(b"ATOM  ") and line[12:16].strip() == b"CA"]
    if len(coords) != len(sequence):
        raise ValueError("Unexpected backbone length")
    for center in range(2, len(coords) - 2):
        a, b, _, d, e = coords[center-2:center+3]
        near, far = sorted((dist(a, d), dist(b, e)))
        if 4.5 < near and far < 5.83 and 5.2 < dist(a, e) < 7.4:
            label = "H"
        elif dist(b, d) > 6.35 and near > 8.3:
            label = "E"
        else:
            label = "C"
        centers[label] += 1
        for i in range(max(0, center - 6), min(len(sequence), center + 7)):
            counts[label][i - center + 6][sequence[i]] += 1


def verify(archive=ROOT / "benchmark/dev.tar.gz", table=ROOT / "submission/counts.json"):
    original = table.read_bytes()
    if sha256(original).hexdigest() != TABLE:
        raise ValueError("Expected the original V0 counts.json")
    counts = {label: [dict.fromkeys("ACDEFGHIKLMNPQRSTVWY", 0) for _ in range(13)]
              for label in "HEC"}
    centers = Counter()
    with archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != ARCHIVE:
            raise ValueError("Unexpected public archive")
        stream.seek(0)
        remaining = None
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for member in tar:
                path = Path(member.name).as_posix()
                if path == "index.sqlite":
                    raw = tar.extractfile(member).read()
                    if sha256(raw).hexdigest() != INDEX:
                        raise ValueError("Unexpected public index")
                    with closing(sqlite3.connect(":memory:")) as db:
                        db.deserialize(raw)
                        remaining = selection(db)
                elif remaining and path in remaining:
                    sequence, digest = remaining.pop(path)
                    structure = tar.extractfile(member).read()
                    if sha256(structure).hexdigest() != digest:
                        raise ValueError("Selected reference differs from its index entry")
                    accumulate(counts, centers, sequence, structure)
    if remaining is None or remaining or counts != json.loads(original):
        raise ValueError("Incomplete selection or count mismatch")
    return {"cases": 420, "centers": centers.total(), "centers_by_class": centers,
            "matching_entries": sum(len(row) for rows in counts.values() for row in rows),
            "selection_order_sha256": ORDER, "table_sha256": TABLE,
            "source_index_sha256": INDEX, "archive_sha256": ARCHIVE}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
