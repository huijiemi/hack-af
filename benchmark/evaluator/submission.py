"""Copy an untrusted artifact to a clean directory and flag obvious rule violations.

The static checks are a first pass only. They cannot establish a program's
intent. Never import a submission on the host, even after these checks.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tokenize

MAX_BYTES = 1 << 20
MAX_ENTRIES = 256
MAX_DEPTH = 8
SAFE_MODULES = frozenset("""
    __future__ argparse array bisect cmath collections copy dataclasses decimal
    enum fractions functools heapq io itertools json math numbers numpy operator
    pathlib random re statistics string sys textwrap time typing
""".split())
BANNED_NAMES = frozenset("""
    __import__ __builtins__ __globals__ __subclasses__ __loader__ __code__
    eval exec compile breakpoint ctypes ctypeslib memmap
""".split())


def _capture(source: Path) -> dict[str, bytes]:
    """Traverse via directory descriptors so path swaps cannot redirect reads."""
    content: dict[str, bytes] = {}
    budget, count = MAX_BYTES, 0
    flags = os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY

    def visit(fd: int, parent: Path, depth: int) -> None:
        nonlocal budget, count
        with os.scandir(fd) as entries:
            for entry in entries:
                name = entry.name
                count += 1
                if count > MAX_ENTRIES or depth > MAX_DEPTH:
                    raise ValueError("Too many files or levels in submission")
                if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", name):
                    raise ValueError("Unsupported file name in submission")
                path = parent / name
                metadata = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISDIR(metadata.st_mode):
                    subfd = os.open(name, flags | os.O_DIRECTORY, dir_fd=fd)
                    try:
                        visit(subfd, path, depth + 1)
                    finally:
                        os.close(subfd)
                    continue
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    raise ValueError(f"Links and special files are forbidden: {path}")
                if path.suffix not in {".py", ".json"} and path != Path("RULES.md"):
                    raise ValueError(f"Unsupported submission file: {path}")
                with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
                    current = os.fstat(stream.fileno())
                    if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1:
                        raise ValueError(f"Unsafe submission file: {path}")
                    data = stream.read(budget + 1)
                budget -= len(data)
                if budget < 0:
                    raise ValueError("Submission exceeds 1 MiB")
                if b"\x00" in data:
                    raise ValueError(f"Binary data in {path}")
                data.decode("utf-8")
                content[str(path)] = data

    try:
        root = os.open(source, flags | os.O_DIRECTORY)
        try:
            visit(root, Path(), 1)
        finally:
            os.close(root)
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("Cannot read submission as a UTF-8 source tree") from exc
    for name in ("predict.py", "RULES.md"):
        if not content.get(name, b"").strip():
            raise ValueError(f"Missing or empty {name}")
    return content


def _audit(folder: Path) -> None:
    """Parse only. No submitted modules are executed, loaded or resolved."""
    local = {p.stem for p in folder.iterdir() if p.is_dir() or p.suffix == ".py"}
    # A fake local file must not make a prohibited standard module look local.
    local -= sys.stdlib_module_names
    for path in sorted(folder.rglob("*")):
        if path.is_dir():
            continue
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
        if path.suffix != ".py":
            continue
        with path.open("rb") as stream:
            encoding, _ = tokenize.detect_encoding(stream.readline)
        if encoding not in ("utf-8", "utf-8-sig"):
            raise ValueError("Source files must be UTF-8")
        tree = ast.parse(path.read_bytes(), filename=path.name, feature_version=(3, 11))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = ([n.name for n in node.names] if isinstance(node, ast.Import)
                         else [node.module or ""])
                for name in names:
                    if not getattr(node, "level", 0) and name.split(".")[0] not in SAFE_MODULES | local:
                        raise ValueError(f"Disallowed import in {path.name}: {name}")
                    if isinstance(node, ast.ImportFrom) and any(n.name in BANNED_NAMES for n in node.names):
                        raise ValueError(f"Disallowed import in {path.name}")
            if isinstance(node, (ast.Name, ast.Attribute)):
                identifier = node.id if isinstance(node, ast.Name) else node.attr
                if identifier in BANNED_NAMES:
                    raise ValueError(f"Disallowed name in {path.name}: {identifier}")


def freeze_submission(source: Path, dest: Path) -> str:
    """Create a validated snapshot at a new trusted path and return its digest."""
    content = _capture(source)
    dest.mkdir()
    try:
        dest.chmod(0o755)
        digest = hashlib.sha256()
        for name, data in sorted(content.items()):
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            parent = path.parent
            while parent != dest:
                parent.chmod(0o755)
                parent = parent.parent
            path.write_bytes(data)
            path.chmod(0o644)
            digest.update(name.encode() + b"\0" + len(data).to_bytes(8, "big") + data)

        # Protect the orchestrator from deeply nested syntax and parser exhaustion.
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", __file__, str(dest.resolve())],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Submission audit timed out") from exc
        if result.returncode:
            raise ValueError(result.stdout.decode(errors="replace").strip() or "Submission audit failed")
        return digest.hexdigest()
    except BaseException:
        shutil.rmtree(dest)
        raise


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        _audit(Path(sys.argv[1]))
    except (ValueError, SyntaxError, RecursionError, MemoryError) as error:
        print(f"Static checks failed: {str(error)[:200]}")
        sys.exit(1)
