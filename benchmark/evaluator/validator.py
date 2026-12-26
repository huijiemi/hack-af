"""Strict single-chain PDB reader. Pass only reserialized coordinates to TM-align."""

import math
import re
from pathlib import Path

from .geometry import BACKBONE, Residue, check_geometry

AA3 = dict(zip(
    "ACDEFGHIKLMNPQRSTVWY",
    "ALA CYS ASP GLU PHE GLY HIS ILE LYS LEU MET ASN PRO GLN ARG SER THR VAL TRP TYR".split(),
    strict=True,
))
MAX_PDB_BYTES = 2 * 1024 * 1024
_COORD = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")


def _coordinate(field: str, line_number: int) -> float:
    s = field.strip()
    if not _COORD.fullmatch(s):
        raise ValueError(f"invalid coordinate on line {line_number}")
    value = float(s)
    if not math.isfinite(value) or len(f"{value:8.3f}") > 8:
        raise ValueError(f"coordinate out of PDB range on line {line_number}")
    # Apply the geometry gates at the same precision seen by TM-align.
    return round(value, 3)


def validate_structure(path: Path, sequence: str) -> list[Residue]:
    """Read a bounded PDB, enforce identity and geometry, return only backbone atoms."""
    if not sequence or any(aa not in AA3 for aa in sequence):
        raise ValueError("expected a nonempty sequence of standard amino acids")
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular PDB file")
    with path.open("rb") as stream:
        data = stream.read(MAX_PDB_BYTES + 1)
    if len(data) > MAX_PDB_BYTES:
        raise ValueError("PDB exceeds 2 MiB")
    if b"\x00" in data:
        raise ValueError("NUL byte in PDB")

    residues: list[Residue] = []
    model = model_end = chain_end = end = False
    for row, line in enumerate(data.decode("ascii").splitlines(), 1):
        if not line.strip():
            continue
        record = line[:6].strip()
        if end:
            raise ValueError(f"data after END on line {row}")
        if record == "MODEL":
            if model or residues:
                raise ValueError("multiple models")
            model = True
        elif record == "ENDMDL":
            if not model or model_end or not residues:
                raise ValueError("unexpected ENDMDL")
            model_end = True
        elif record == "TER":
            if not residues or chain_end:
                raise ValueError("unexpected TER")
            chain_end = True
        elif record == "END":
            end = True
        elif record == "HETATM":
            raise ValueError("HETATM records are not permitted")
        elif record == "ATOM":
            if model_end or chain_end:
                raise ValueError("ATOM after ENDMDL or TER")
            if len(line) < 54 or line[21] != "A" or line[16] != " " or line[26] != " ":
                raise ValueError(f"expected chain A without alternate locations or insertions on line {row}")
            name = line[12:16].strip()
            number = line[22:26].strip()
            if not name or not number.isdigit():
                raise ValueError(f"invalid atom or residue number on line {row}")
            index = int(number)
            if not 1 <= index <= len(sequence) or index not in (len(residues), len(residues) + 1):
                raise ValueError(f"residues must be consecutive from 1 on line {row}")
            if line[17:20] != AA3[sequence[index - 1]]:
                raise ValueError(f"sequence mismatch at residue {index}")
            if index > len(residues):
                residues.append({})
            if name in residues[-1]:
                raise ValueError(f"duplicate {name} at residue {index}")
            residues[-1][name] = (
                _coordinate(line[30:38], row),
                _coordinate(line[38:46], row),
                _coordinate(line[46:54], row),
            )
    if model and not model_end:
        raise ValueError("missing ENDMDL")
    if len(residues) != len(sequence):
        raise ValueError(f"expected {len(sequence)} residues, found {len(residues)}")
    for i, atoms in enumerate(residues, 1):
        missing = [name for name in BACKBONE if name not in atoms]
        if missing:
            raise ValueError(f"missing {', '.join(missing)} at residue {i}")
    check_geometry(residues)
    return [{name: atoms[name] for name in BACKBONE} for atoms in residues]


def write_backbone(path: Path, sequence: str, residues: list[Residue]) -> None:
    """Write fixed-width chain A coordinates without untrusted records or fields."""
    with path.open("w", encoding="ascii") as f:
        serial = 0
        for number, (aa, atoms) in enumerate(zip(sequence, residues, strict=True), 1):
            for name in BACKBONE:
                serial += 1
                x, y, z = atoms[name]
                f.write(
                    f"ATOM  {serial:5d}  {name:<3}"
                    f" {AA3[aa]} A{number:4d}    {x:8.3f}{y:8.3f}{z:8.3f}"
                    f"  1.00  0.00          {name[0]:>2s}\n"
                )
        f.write("TER\nEND\n")
