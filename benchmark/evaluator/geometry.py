"""Competition gates for backbone geometry in Angstroms (not a force field)."""

from itertools import product
from math import acos, atan2, degrees, dist, floor, fsum, hypot
from statistics import fmean

Point = tuple[float, float, float]
Residue = dict[str, Point]
BACKBONE = ("N", "CA", "C", "O")
MIN_SEPARATION = 1.5
_NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))


class GeometryError(ValueError):
    """The coordinates violate a contest geometry gate."""


def _check(a: Point, b: Point, low: float, high: float, label: str) -> None:
    length = dist(a, b)
    if not low - 1e-9 <= length <= high + 1e-9:
        raise GeometryError(f"{label} distance {length:.3f} outside [{low}, {high}] A")


def check_geometry(residues: list[Residue]) -> None:
    """Check peptide continuity and clashes between non-adjacent residues."""
    cells: dict[tuple[int, int, int], list[tuple[int, str, Point]]] = {}
    for index, atoms in enumerate(residues, start=1):
        _check(atoms["N"], atoms["CA"], 1.30, 1.60, f"{index} N-CA")
        _check(atoms["CA"], atoms["C"], 1.35, 1.70, f"{index} CA-C")
        _check(atoms["C"], atoms["O"], 1.10, 1.40, f"{index} C-O")
        if index > 1:
            prev = residues[index - 2]
            _check(prev["C"], atoms["N"], 1.20, 1.50, f"{index-1}-{index} C-N")
            _check(prev["CA"], atoms["CA"], 2.70, 4.20, f"{index-1}-{index} CA-CA")

        # A pair within the cutoff must be in the same or neighboring cell.
        for name in BACKBONE:
            point = atoms[name]
            x, y, z = (floor(p / MIN_SEPARATION) for p in point)
            for dx, dy, dz in _NEIGHBORS:
                for j, other, q in cells.get((x + dx, y + dy, z + dz), ()):
                    if index - j > 1 and dist(point, q) < MIN_SEPARATION - 1e-9:
                        raise GeometryError(f"clash between {j} {other} and {index} {name}")
            cells.setdefault((x, y, z), []).append((index, name, point))


def _sub(a: Point, b: Point) -> Point:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a: Point, b: Point) -> float:
    return fsum(x * y for x, y in zip(a, b))


def _torsion(a: Point, b: Point, c: Point, d: Point) -> float | None:
    axis = _sub(c, b)
    n1 = _cross(_sub(b, a), axis)
    n2 = _cross(axis, _sub(d, c))
    if min(hypot(*n1), hypot(*n2)) < 1e-9:
        return None
    return degrees(atan2(_dot(axis, _cross(n1, n2)), hypot(*axis) * _dot(n1, n2)))


def diagnostics(residues: list[Residue]) -> dict:
    """Non-scoring N-CA-C angle and 60-degree Ramachandran histogram."""
    angles = []
    rama = [[0] * 6 for _ in range(6)]
    for i, r in enumerate(residues):
        a, b = _sub(r["N"], r["CA"]), _sub(r["C"], r["CA"])
        cosine = _dot(a, b) / (hypot(*a) * hypot(*b))
        angles.append(degrees(acos(min(1, max(-1, cosine)))))
        if 0 < i < len(residues) - 1:
            backbone = r["N"], r["CA"], r["C"]
            phi = _torsion(residues[i-1]["C"], *backbone)
            psi = _torsion(*backbone, residues[i+1]["N"])
            if phi is not None and psi is not None:
                rama[floor((phi + 180) / 60) % 6][floor((psi + 180) / 60) % 6] += 1
    return {"mean_n_ca_c_deg": round(fmean(angles), 3), "phi_psi_bins_60_deg": rama}
