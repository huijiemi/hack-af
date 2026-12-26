"""One disposable local Docker container per prediction. Never executes code locally."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import selectors
import subprocess
from tempfile import TemporaryDirectory
import time

MAX_OUTPUT = 2 << 20


def _docker(*args: str) -> str:
    """Control plane only. Never buffer arbitrary contestant output here."""
    try:
        return subprocess.run(
            ["docker", *args], check=True, capture_output=True, text=True, timeout=30,
        ).stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"docker {args[0]} failed: {exc.stderr[:500]}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Cannot run docker {args[0]}: {exc}") from exc


def _bind(source: Path, target: str) -> str:
    absolute = str(source.resolve(strict=True))
    if any(c in absolute for c in ',\r\n"'):
        raise ValueError("Unsupported character in bind source")
    return f"type=bind,source={absolute},target={target},readonly"


def _stream(container: str, timeout: int) -> tuple[int, bytes]:
    """Cap stdout even if the untrusted process writes directly to PID 1's pipes."""
    deadline = time.monotonic() + timeout
    data = bytearray()
    with subprocess.Popen(
        ["docker", "start", "--attach", container],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as client:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(client.stdout, selectors.EVENT_READ)
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0 or not selector.select(left):
                        raise TimeoutError
                    chunk = os.read(client.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > MAX_OUTPUT:
                        raise OverflowError
            try:
                code = client.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError from exc
            return code, bytes(data)
        finally:
            if client.poll() is None:
                client.kill()


def _collect(container: str, output: Path, timeout: int) -> str:
    try:
        client_code, data = _stream(container, timeout)
    except TimeoutError:
        return "timeout"
    except OverflowError:
        return "output_error"
    except OSError as exc:
        raise RuntimeError("Cannot start prediction container") from exc

    try:
        state = json.loads(_docker("inspect", "--format", "{{json .State}}", container))
        code = state["ExitCode"]
        if state["Status"] != "exited" or state.get("Error"):
            raise RuntimeError(f"Container failure: {state.get('Error') or state['Status']}")
        if state["OOMKilled"]:
            return "oom"
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Malformed container status") from exc
    if client_code not in (0, code):
        raise RuntimeError("Docker attach failed")
    if code == 74 or (code == 0 and not data):
        return "output_error"
    if code != 0:
        return "runtime_error"
    # Only the host writes to the host filesystem. No untrusted path extraction.
    with output.open("xb") as dest:
        dest.write(data)
    return "ok"


def run_prediction(
    submission: Path, sequence: str, output: Path, *,
    image: str = "af-contest-runner:local", timeout: int = 120, seed: int = 42,
) -> dict:
    """Run a frozen submission. Infrastructure failures invalidate the evaluation."""
    if not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]{1,250}", sequence):
        raise ValueError("Expected a standard sequence of 1 to 250 residues")
    if timeout <= 0 or not image or image.startswith("-"):
        raise ValueError("Invalid timeout or image")
    with TemporaryDirectory(prefix="af-input-") as folder:
        fasta = Path(folder) / "sequence.fasta"
        fasta.write_text(f">target\n{sequence}\n", encoding="ascii")
        fasta.chmod(0o644)
        container = _docker(
            "create", "--pull=never", "--read-only", "--network=none",
            "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--cpus=2", "--memory=4g", "--memory-swap=4g", "--pids-limit=64",
            "--ulimit=core=0:0", "--ulimit=nofile=256:256", "--log-driver=none",
            "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777",
            "--tmpfs=/output:rw,nosuid,nodev,noexec,size=4m,mode=1777",
            "--mount", _bind(submission, "/submission"),
            "--mount", _bind(fasta, "/input/sequence.fasta"),
            image, str(int(seed)),
        )
        if not re.fullmatch(r"[a-f0-9]{64}", container):
            raise RuntimeError("Missing Docker container identifier")
        start = time.monotonic()
        try:
            status = _collect(container, output, timeout)
            return {"status": status, "runtime_sec": round(time.monotonic() - start, 6)}
        finally:
            _docker("rm", "--force", "--volumes", container)
