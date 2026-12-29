"""Discover and stage Quick registrations from a trusted App export. Offline, no Git index writes."""
from __future__ import annotations

import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempts, cloud_client, cloud_queue, cloud_quota, experiment_archive, paired
from tools import quick_experiments as quick
from tools.attempts import number, require


def write_pins(path, previous, additions, *, replace=None):
    """Update one literal REVIEWED map. Only explicitly verified prior pins may change."""
    replace = replace or {}
    require(all(k in previous and previous[k] == old and k in additions for k, old in replace.items())
            and all(k in replace or k not in previous or previous[k] == value for k, value in additions.items()),
            "Conflicting reviewed pins")
    merged = {**previous, **additions}
    require(all((quick.valid_id(k) or number(k)) and paired._matches(paired._DIGEST, v) for k, v in merged.items()),
            "Expected reviewed IDs and SHA-256 digests")
    if merged == previous:
        return
    raw = experiment_archive._read(path, 4 << 20)
    line, = [node for node in ast.parse(raw).body
             if isinstance(node, ast.Assign) and len(node.targets) == 1
             and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "REVIEWED"]
    require(isinstance(line.value, ast.Dict) and len(line.value.keys) == len(previous)
            and ast.literal_eval(line.value) == previous, "Review pin source changed")
    source = raw.splitlines(keepends=True)
    entries = "".join(f"    {key!r}: {value!r},\n" for key, value in sorted(merged.items()))
    source[line.lineno - 1:line.end_lineno] = [("REVIEWED = {\n" + entries + "}\n").encode()]
    path.write_bytes(b"".join(source))


class Runs:
    """Serve only the exact Actions metadata supplied by the dedicated App."""
    def __init__(self, rows):
        self.rows = {f"repos/{quick.PROJECT}/actions/runs/{number(r['id'])}": r for r in rows}
        require(len(rows) == len(self.rows), "Repeated run")

    def api(self, path):
        return self.rows[path]


def _completed(ledger):
    for row in ledger:
        if not cloud_quota.actions_bot(row.get("user") or {}):
            continue
        lines = (row.get("body") or "").splitlines()
        marker = cloud_queue.STATUS.fullmatch(lines[0]) if len(lines) > 1 else None
        if marker and marker[1] == "quick" and cloud_client.status_state(lines[1]) == "completed":
            yield "Q" + marker[2]


def _upgrade(old, fields, digest):
    """Only a later opt-in can upgrade uncredited metadata. The original evidence stays fixed."""
    changing = {"repo", "author_id", "contributor", "public_credit", "archive_code", "consent"}
    require(all(old[k] == value for k, value in fields.items() if k not in changing)
            and digest in (None, old["patch_sha256"]), "Conflicting Quick source")
    if all(old[k] == fields[k] for k in changing):
        return False
    require(not old["public_credit"] and fields["consent"] > old["consent"]
            and (not old["archive_code"] or fields["archive_code"])
            and (fields["public_credit"] or (fields["archive_code"] and not old["archive_code"])),
            "Review the permission change separately")
    return True


def batch(repo, data, ids=(), *, discover=False, write=False, pin=False):
    """A discovery pass only needs the trusted issue ledger and current dev history."""
    require(not (discover and write) and (not pin or write), "Cannot write during discovery or pin without writing")
    require(isinstance(data, dict) and paired._matches(cloud_client.SHA, data["dev"])
            and isinstance(data["ledger"], list) and isinstance(data.get("artifacts", {}), dict),
            "Expected a trusted App export")
    ledger = data["ledger"]
    require(len({number(r["id"]) for r in ledger}) == len(ledger), "Duplicate comment in App export")
    line = set(quick._git(repo, "rev-list", "--first-parent", data["dev"]).decode().split())
    runs = Runs(data.get("runs", []))
    selected = sorted(set(ids or _completed(ledger)))
    require(all(map(quick.valid_id, selected)), "Expected Quick request IDs")
    archive = quick.ARCHIVE
    require(archive.resolve(strict=True) == archive, "Unexpected Quick archive")
    pending, skipped, pins, prior, files = [], {}, {}, {}, {}
    for qid in selected:
        reason = "invalid_evidence"
        try:
            identified = quick.identify(repo, qid, ledger, line)
            fields, source, _, digest, artifact_pin = identified
            old = None
            if qid in quick.REVIEWED:
                reason = "review_existing_record"
                old = quick.get(qid)
                if not _upgrade(old, fields, digest):
                    continue
            if discover:
                pending.append(dict(id=qid, repo=source, run=fields["run"], base_commit=fields["base_commit"],
                                    candidate_commit=fields["candidate_commit"], artifact_sha256=artifact_pin,
                                    previous_pin=quick.REVIEWED.get(qid)))
                continue
            if fields["run"] and f"repos/{quick.PROJECT}/actions/runs/{fields['run']}" not in runs.rows:
                skipped[qid] = "missing_run"
                continue
            artifact = data.get("artifacts", {}).get(qid)
            reason = "invalid_artifact_or_run" if artifact is not None else "check_git_objects_or_run"
            row = quick.resolve(repo, runs, identified, artifact=artifact, previous=old)
            raw = attempts.encode(row)
            require(len(raw) <= quick.LIMIT, "Oversized evidence")
            path = archive / f"{qid}.json"
            reason = "review_existing_record"
            if old is not None:
                require(not write or pin, "An upgrade needs the new pin")
                require(row["fingerprints"] == old["fingerprints"] and row["patch_sha256"] == old["patch_sha256"]
                        and (old["snapshot"] is None or row["snapshot"] == old["snapshot"])
                        and (old["hypothesis"] is None or row["hypothesis"] == old["hypothesis"]),
                        "Existing evidence changed")
                prior[qid] = quick.REVIEWED[qid]
            elif path.exists():
                require(experiment_archive._read(path, quick.LIMIT) == raw, "Conflicting proposal")
            files[qid] = (path, raw)
            pins[qid] = sha256(raw).hexdigest()
        except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError):
            # A removed fork or incomplete historical receipt must not discard other verified rows.
            skipped[qid] = reason
    if discover:
        return dict(pending=pending, skipped=skipped)
    if write:
        for qid, (path, raw) in files.items():
            if qid in prior:
                require(sha256(experiment_archive._read(path, quick.LIMIT)).hexdigest() == prior[qid],
                        "Previous evidence changed")
                path.write_bytes(raw)
            elif not path.exists():
                with path.open("xb") as stream:
                    stream.write(raw)
        if pin:
            write_pins(Path(quick.__file__).resolve(), quick.REVIEWED, pins, replace=prior)
    return dict(pins=pins, skipped=skipped)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", type=Path, default=ROOT, help="Read-only local Git object source")
    parser.add_argument("--input", type=Path, required=True, help="Trusted, complete App export")
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--write", action="store_true", help="Write verified files to this trusted checkout")
    parser.add_argument("--pin", action="store_true", help="Also propose review pins for the registration PR")
    parser.add_argument("ids", nargs="*", help="Only these Q IDs, default all completed Quick requests")
    args = parser.parse_args(argv)
    try:
        raw = experiment_archive._read(args.input, 256 << 20)
        result = batch(args.repo, paired._json(raw.decode("utf-8-sig")), args.ids,
                       discover=args.discover, write=args.write, pin=args.pin)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, subprocess.SubprocessError):
        parser.error("Cannot verify the App export, checkout or registration files.")


if __name__ == "__main__":
    main()
