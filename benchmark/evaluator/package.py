"""Create and import canonical AF-Contest submission ZIPs without executing code."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .submission import MAX_BYTES, MAX_DEPTH, MAX_ENTRIES, freeze_submission

# Includes room for the local and central headers, even at maximum path depth.
MAX_ARCHIVE_BYTES = 2 * MAX_BYTES


def _encode(root: Path) -> bytes:
    """Fixed metadata and no compression keep ZIPs identical across machines."""
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                entry = ZipInfo(path.relative_to(root).as_posix(), (1980, 1, 1, 0, 0, 0))
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(entry, path.read_bytes(), compress_type=ZIP_STORED)
    return buf.getvalue()


def _receipt(raw: bytes, digest: str) -> dict[str, str]:
    return {"submission_sha256": digest, "archive_sha256": hashlib.sha256(raw).hexdigest(),
            "whitebox_review": "pending"}


def pack(submission: Path, out: Path) -> dict[str, str]:
    """Snapshot once, then package exactly the files the evaluator hashed."""
    if out.resolve().is_relative_to(submission.resolve()):
        raise ValueError("Choose an output outside the submission directory")
    with TemporaryDirectory() as tmp:
        frozen = Path(tmp) / "frozen"
        digest = freeze_submission(submission, frozen)
        raw = _encode(frozen)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as stream:
        stream.write(raw)
    return _receipt(raw, digest)


def _read_archive(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Expected a regular ZIP file")
        raw = stream.read(MAX_ARCHIVE_BYTES + 1)
    if len(raw) > MAX_ARCHIVE_BYTES:
        raise ValueError("Archive exceeds 2 MiB")
    return raw


def _stage(raw: bytes, root: Path) -> None:
    """Read only flat file records into a private scratch directory."""
    with ZipFile(BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES:
            raise ValueError("Too many ZIP entries")
        budget = MAX_BYTES
        seen = set()
        for entry in entries:
            parts = entry.orig_filename.split("/")
            if (entry.orig_filename != entry.filename or entry.filename in seen
                    or len(parts) > MAX_DEPTH
                    or not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", p)
                               for p in parts)):
                raise ValueError("Unsafe or duplicate ZIP entry name")
            if (not stat.S_ISREG(entry.external_attr >> 16) or entry.flag_bits
                    or entry.compress_type != ZIP_STORED or entry.compress_size != entry.file_size):
                raise ValueError("Expected regular uncompressed files from AF-Contest pack")
            seen.add(entry.filename)
            budget -= entry.file_size
            if budget < 0:
                raise ValueError("Submission exceeds 1 MiB")
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(archive.read(entry))
    # Disallow hidden trailing data, comments and local/central header ambiguity.
    if _encode(root) != raw:
        raise ValueError("Noncanonical ZIP. Recreate it with AF-Contest pack")


def unpack(archive: Path, out: Path, expected_sha256: str | None = None) -> dict[str, str]:
    """Import a contestant's ZIP into a new directory under a trusted parent."""
    raw = _read_archive(archive)
    if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Archive SHA-256 mismatch")
    with TemporaryDirectory() as tmp:
        try:
            _stage(raw, Path(tmp))
        except (BadZipFile, NotImplementedError, EOFError) as exc:
            raise ValueError("Invalid submission ZIP") from exc
        out.parent.mkdir(parents=True, exist_ok=True)
        digest = freeze_submission(Path(tmp), out)
    return _receipt(raw, digest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("pack", help="Audit and create a reproducible ZIP")
    create.add_argument("--submission", type=Path, required=True)
    create.add_argument("--out", type=Path, required=True, help="New ZIP outside the submission")
    restore = commands.add_parser("unpack", help="Check and freeze a ZIP made by pack")
    restore.add_argument("--archive", type=Path, required=True)
    restore.add_argument("--out", type=Path, required=True, help="New directory")
    restore.add_argument("--expected-sha256", help="Check the recorded archive_sha256 on import")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            result = pack(args.submission, args.out)
        else:
            result = unpack(args.archive, args.out, args.expected_sha256)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
