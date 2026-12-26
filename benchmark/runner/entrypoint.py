"""Container-only adapter. Stdout carries a single bounded PDB, never logs."""
import os
import stat
import subprocess
import sys

PDB = "/output/prediction.pdb"
LIMIT = 2 * 1024 * 1024

result = subprocess.run(
    [sys.executable, "-B", "/submission/predict.py", "--input",
     "/input/sequence.fasta", "--output", PDB, "--seed", sys.argv[1]],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
if result.returncode:
    sys.exit(1)
try:
    fd = os.open(PDB, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            sys.exit(74)
        data = stream.read(LIMIT + 1)
    if not 0 < len(data) <= LIMIT:
        sys.exit(74)
except OSError:
    sys.exit(74)
sys.stdout.buffer.write(data)
