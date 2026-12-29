"""Import reviewed #32 Quick evidence from GitHub. No candidate checkout or score registration."""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import (attempts, cloud_client, cloud_queue, cloud_quota, cloud_task, cloud_workflow,
                   improve_publish, improve_review, paired, tiers)
from tools.attempts import number, require

ARCHIVE = ROOT / "records/quick-experiments"
# The batch importer can propose pins on a topic branch. Only trust them after owner review.
REVIEWED = {
    'Q8177409714': 'fd366465df40140f948414b2b37400b6207e58825d76d2c67c0003aebb774cab',
    'Q8177636618': '4f743847114f9055ab0a095d8bbb6ad0e9dc0f5b07d2195e8780c5ffb609d6a0',
    'Q8177900673': 'f1e25397150421b3d71c52809adc7b4e34e4fe098d89e9662475d5af855ff7ac',
    'Q8177903388': '0d19ed9973f6d61d858a4d95d720d8a15dcb62658c9e38525ca70aea59e08ce8',
    'Q8177908861': 'f01cbc5788ebc1e4de18197fd68e1bcbf06ccd6197548ca7465008eebdb0ce98',
    'Q8184537485': '7e9af34ce7041b82343b52f97edef6125672cd0bc450b8a08f122528d20fcb1d',
    'Q8184754718': 'f544a716d0959310e247f85b0ec621052d3c26b3db32cb5d55029f552213ebdb',
    'Q8188189113': '25b2c1782469c5819f7caa26342dd73454c755920346f6af101573f85d1120c3',
    'Q8189145009': '0699d4082886b242edd07b0d8dd1a492931a73938240b2e9167d79bce61265e5',
}
PROJECT = cloud_client.PROJECT
LIMIT = 16 << 20
SIZE = tiers.SIZES["quick"]
MAX_FINGERPRINTS = 8192
MARK = "<!-- hack-af-quick-evidence:v1 "
INDEX = "<!-- hack-af-quick-index:v1 "
_git = improve_review._git


def valid_id(qid):
    return paired._matches(r"Q[1-9][0-9]{0,18}", qid) and int(qid[1:]) < 2**63


def _scores(scores):
    """Decode only numeric pairs in pinned public order. An incomplete run has no such receipt."""
    from tools import evidence
    require(type(scores) is list and len(scores) == SIZE, "Expected every Quick case")
    version, panel = evidence.panel(SIZE)
    dataset = dict(version=version, archive_sha256=evidence.compare.install_dev.ARCHIVE)
    rows = []
    for pair, (name, _) in zip(scores, panel, strict=True):
        require(type(pair) is list and len(pair) == 2 and all(map(paired._numeric, pair)),
                "Invalid Quick pair")
        a, b = pair
        rows.append(dict(id=name, base_status="ok", candidate_status="ok",
                         base_score=a, candidate_score=b, delta=b - a))
    stats = tiers.breakdown(rows)["cumulative"][0]
    result = dict(base_mean=stats["base"], candidate_mean=stats["candidate"], delta=stats["delta"],
                  base_valid=SIZE, candidate_valid=SIZE, win=stats["wins"], tie=stats["ties"], loss=stats["losses"])
    return dataset, rows, result


def marker(repo, run, request_hash, base, head, result):
    """Attach bounded public evidence to the existing bot reply. Never interpolate Harbor text."""
    dataset, _, stats = _scores(result["scores"])
    require(paired._matches(paired._DIGEST, request_hash) and all(result[k] == v for k, v in stats.items()),
            "Inconsistent Quick receipt")
    patch = sha256(improve_review.patch_bytes(repo, base, head)).hexdigest()
    scores = json.dumps(result["scores"], separators=(",", ":"), allow_nan=False)
    return f"\n{MARK}{number(run)} {request_hash} {patch} {dataset['archive_sha256']} {scores} -->"


def _legacy(detail, base, head):
    # Both historical reply formats carried the exact pair, tier, seed and validity counts.
    # Never reconstruct a vector of observations from the rounded means.
    suffix = "Only the independent 1,000-case GitHub Actions check can qualify a predictor PR."
    mean = r"([01]\.\d{7})"
    gain = r"([+-][01]\.\d{7})"
    counts = r"(\d{1,2}) wins? · (\d{1,2}) ties? · (\d{1,2}) (?:loss|losses)"
    old = (re.escape("Development only · 12 paired cases · seed 42\n\n"
                     "| Revision | Mean TM-score | Valid |\n| --- | ---: | ---: |\n"
                     f"| dev `{base}` | ") + mean + re.escape(f" | 12/12 |\n| Candidate `{head}` | ")
           + mean + re.escape(" | 12/12 |\n\n**Δ ") + gain + re.escape("** · ") + counts)
    newer = (re.escape("Public development only · seed 42 · 12 paired cases\n\n"
                       f"dev `{base}` · Candidate `{head}`\n\n"
                       "| First cases | dev mean TM-score | Candidate mean TM-score | Δ | dev valid | Candidate valid | Paired outcomes |\n"
                       "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |\n| 12 | ")
             + mean + r" \| " + mean + r" \| " + gain + r" \| 12/12 \| 12/12 \| " + counts + r" \|")
    for pattern in (old, newer):
        match = re.fullmatch(pattern + re.escape("\n\n" + suffix), detail)
        if match:
            a, b, delta = map(float, match.groups()[:3])
            require(a <= 1 and b <= 1 and abs(b - a - delta) <= 2e-7
                    and sum(map(int, match.groups()[3:])) == SIZE, "Invalid historical Quick result")
            return
    raise ValueError("Expected an official, fully valid historical Quick result")


def _check_run(client, run, base, result):
    data = client.api(f"repos/{PROJECT}/actions/runs/{number(run)}")
    require(data["id"] == run and data["repository"]["full_name"] == PROJECT
            and data["path"] == ".github/workflows/cloud-quick.yml"
            and data["event"] in ("issue_comment", "workflow_dispatch", "schedule")
            and data["head_branch"] == "dev" and data["head_sha"] == base
            and data["run_attempt"] == 1 and data["status"] == "completed" and data["conclusion"] == "success"
            and data["created_at"] <= result["created_at"] <= data["updated_at"],
            "Expected the matching successful protected Quick workflow")


def _check_comment(row):
    require(row["issue_url"] == "https://api.github.com/" + cloud_queue.THREAD
            and row["created_at"] == row["updated_at"], "Expected an unedited #32 comment")
    datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    return number(row["id"])


def _consent(qid, request, ledger):
    # Only the same account may replace both independent choices. Newest declaration wins.
    prefix = f"/hack-af consent {qid}"
    row = max((r for r in ledger if r["id"] > request["id"]
               and (r.get("user") or {}).get("id") == request["user"]["id"]
               and (r.get("body") or "").startswith(prefix + " ")), key=lambda r: r["id"], default=None)
    if row is None:
        cid = request["id"]
        choice = cloud_client.REQUEST.fullmatch(request["body"]).groups()[-2:]
    else:
        cid = _check_comment(row)
        match = re.fullmatch(re.escape(prefix) + r"(?: none|" + cloud_client.OPTIONS + ")", row["body"])
        require(match and row["user"]["type"] == "User", "Confirm both Quick permissions with the author")
        choice = match.groups()
    return cid, bool(choice[0]), bool(choice[1])


def recheck_consent(client, record, *, ledger=None):
    """A later correction or withdrawal invalidates the old pin for a new credit decision."""
    qid = record["id"]
    require(valid_id(qid) and record["public_credit"] is True, "Missing Quick attribution permission")
    if ledger is None:
        ledger = list(cloud_quota.comments(client, cloud_queue.PATH))
    request, = [r for r in ledger if r["id"] == int(qid[1:])]
    receipt, = [r for r in ledger if r["id"] == record["result"]]
    _check_comment(request)
    _check_comment(receipt)
    user = request["user"]
    require(user["type"] == "User" and user["id"] == record["author_id"]
            and user["login"].casefold() == record["contributor"].casefold()
            and request["created_at"] == record["created_at"]
            and cloud_queue.fingerprint(request) == record["request_sha256"]
            and cloud_quota.actions_bot(receipt["user"]) and cloud_queue.fingerprint(receipt) == record["result_sha256"]
            and _consent(qid, request, ledger) == (record["consent"], True, record["archive_code"]),
            "Quick source or consent changed. Review the record again.")
    return True


def _result(ledger, request, base, head, legacy):
    cid = request["id"]
    replies = []
    for row in ledger:
        if not cloud_quota.actions_bot(row.get("user") or {}):
            continue
        marker, _, body = (row.get("body") or "").replace("\r\n", "\n").partition("\n")
        if marker == f"<!-- hack-af-quick:{cid} -->":
            state, _, detail = body.partition("\n\n")
            status = cloud_client.status_state(state)
            if status in cloud_client.FINAL:
                require(status == "completed", "Expected a completed Quick run")
                replies.append((row, detail))
    require(len(replies) == 1 and _check_comment(replies[0][0]) > cid, "Expected one official Quick completion")
    receipt, detail = replies[0]
    summary, sep, extra = detail.partition("\n" + MARK)
    run = cases = dataset = patch_digest = artifact_digest = None
    if sep:
        extra, index, raw_pin = extra.partition("\n" + INDEX)
        if index:
            require(re.fullmatch(r"[a-f0-9]{64} -->", raw_pin), "Malformed Quick artifact pin")
            artifact_digest = raw_pin[:64]
        match = re.fullmatch(r"([1-9]\d{0,18}) ([a-f0-9]{64}) ([a-f0-9]{64}) ([a-f0-9]{64}) (.+) -->", extra)
        require(match and match[2] == cloud_queue.fingerprint(request), "Quick evidence differs from request")
        patch_digest = match[3]
        run = int(match[1])
        dataset, cases, stats = _scores(paired._json(match[5]))
        require(match[4] == dataset["archive_sha256"] and cloud_workflow.summary(stats, base, head) == ("completed", summary),
                "Quick evidence differs from the official result")
    else:
        require(legacy, "Missing Quick evidence")
        _legacy(summary, base, head)
    slots = [r for r in ledger if cloud_quota.actions_bot(r.get("user") or {})
             and (r.get("body") or "").startswith(f"<!-- hack-af-slot:v1 {cid} ")]
    if slots or run:
        require(len(slots) == 1 and cid < _check_comment(slots[0]) < receipt["id"], "Missing Quick grant")
        lines = slots[0]["body"].splitlines()
        require(lines[0] == f"<!-- hack-af-slot:v1 {cid} {request['user']['id']} {head} -->"
                and cloud_quota.FULL_MARKER not in lines, "Quick grant mismatch")
        dispatch = cloud_queue.DISPATCH.fullmatch(lines[1]) if len(lines) > 1 else None
        if dispatch:
            require(run is None or run == int(dispatch[1]), "Wrong dispatch")
            run = int(dispatch[1])
        else:
            require(run is None, "Missing Quick dispatch")
    evidence = dict(result=receipt["id"], result_sha256=cloud_queue.fingerprint(receipt),
                    run=run, cases=cases, dataset=dataset, seed=42, tier="quick")
    return receipt, evidence, patch_digest, artifact_digest


def _line(repo, client):
    tip = improve_publish._tip(client, PROJECT, "dev")
    return set(_git(repo, "rev-list", "--first-parent", tip).decode().split())


def identify(repo, qid, ledger, line):
    """Validate the issue and base before looking up the workflow run or fetching any objects."""
    require(valid_id(qid), "Expected Q followed by the original request comment ID")
    cid = int(qid[1:])
    request, = [r for r in ledger if r["id"] == cid]
    author = request["user"]
    require(_check_comment(request) == cid and author["type"] == "User" and number(author["id"])
            and paired._matches(improve_publish._LOGIN, author["login"]), "Expected a Quick request by a user")
    source, _, base, head, tier = cloud_client.parse_request(request["body"])
    require(tier == "quick" and source.lower() in (PROJECT, author["login"].lower() + "/hack-af")
            and base in line, "Wrong account, tier or development baseline")
    legacy = not _git(repo, "ls-tree", base, "--", "tools/quick_experiments.py")
    receipt, evidence, digest, artifact = _result(ledger, request, base, head, legacy)
    consent, credit, archive = _consent(qid, request, ledger)
    fields = dict(id=qid, repo=source if credit else None, author_id=author["id"] if credit else None,
                  contributor=author["login"] if credit else None, created_at=request["created_at"],
                  base_commit=base, candidate_commit=head, request_sha256=cloud_queue.fingerprint(request),
                  consent=consent, public_credit=credit, archive_code=archive, **evidence)
    return fields, source, receipt, digest, artifact


def _material(repo, base, head, archive):
    """Build an index from bounded Git objects. The patch itself requires separate permission."""
    from tools import attribution_review
    cloud_task.validate(repo, base, head)
    patch = improve_review.patch_bytes(repo, base, head)
    digest = sha256(patch).hexdigest()
    hypothesis = None
    if archive and int(_git(repo, "cat-file", "-s", head)) <= 65536:
        try:
            subject = _git(repo, "show", "--no-patch", "--format=%s", head).decode().strip()
            attempts._line(subject)
            hypothesis = subject
        except ValueError:
            pass  # Omit unsafe or unusable commit prose.
    if archive:
        _check_patch(patch, digest)
    return dict(patch_sha256=digest, fingerprints=attribution_review.fingerprints(repo, base, head),
                snapshot=patch.decode() if archive else None, hypothesis=hypothesis,
                hypothesis_source="commit_subject" if hypothesis else None)


def _check_patch(patch, digest):
    from tools import replay
    require(0 < len(patch) <= replay.MAX_PATCH and sha256(patch).hexdigest() == digest
            and b"\0" not in patch and b"\nGIT binary patch\n" not in patch and not replay.SENSITIVE.search(patch),
            "Do not archive an unsafe or mismatched Quick patch")


def capture(repo, work, item, ledger, base, head):
    """Produce exactly one optional Actions artifact while the worker still has the candidate."""
    from tools import evidence
    request, = [r for r in ledger if r["id"] == item.cid]
    user = request["user"]
    require(_check_comment(request) == item.cid and user["type"] == "User" and number(user["id"]) == item.uid
            and cloud_queue.fingerprint(request) == item.digest
            and cloud_client.parse_request(request["body"])[2:] == (base, head, "quick"), "Stale Quick request")
    qid = f"Q{item.cid}"
    consent, credit, archive = _consent(qid, request, ledger)
    artifact = dict(id=qid, run=number(item.run), base_commit=base, candidate_commit=head,
                    request_sha256=item.digest, created_at=request["created_at"],
                    consent=consent, public_credit=credit, archive_code=archive,
                    tier="quick", seed=42, limit=SIZE, archive_sha256=evidence.compare.install_dev.ARCHIVE,
                    **_material(repo, base, head, archive))
    raw = attempts.encode(artifact)
    require(len(raw) <= LIMIT, "Oversized Quick evidence artifact")
    with (work / "quick-evidence.json").open("xb") as stream:
        stream.write(raw)
    return f"\n{INDEX}{sha256(raw).hexdigest()} -->"


def resolve(repo, client, identified, *, artifact=None, previous=None, hypothesis=None):
    """Use only a workflow-bound artifact, a pinned immutable prior source, or the exact Git pair."""
    fields, _, receipt, digest, expected = identified
    qid, base, head = fields["id"], fields["base_commit"], fields["candidate_commit"]
    if fields["run"]:
        _check_run(client, fields["run"], base, receipt)
    keys = ("patch_sha256", "snapshot", "fingerprints", "hypothesis", "hypothesis_source")
    if artifact is not None:
        bound = ("id", "run", "base_commit", "candidate_commit", "request_sha256", "created_at", "tier", "seed")
        extra = ("consent", "public_credit", "archive_code", "limit", "archive_sha256")
        raw = attempts.encode(artifact)
        require(expected and len(raw) <= LIMIT and sha256(raw).hexdigest() == expected
                and isinstance(artifact, dict) and set(artifact) == set(bound + keys + extra)
                and all(artifact[k] == fields[k] for k in bound)
                and artifact["limit"] == SIZE and artifact["archive_sha256"] == fields["dataset"]["archive_sha256"]
                and number(artifact["consent"]) <= fields["consent"]
                and artifact["archive_code"] is (artifact["snapshot"] is not None)
                and (artifact["consent"] != fields["consent"]
                     or all(artifact[k] is fields[k] for k in ("archive_code", "public_credit"))),
                "Unexpected Quick artifact")
    saved = artifact if artifact is not None else previous
    if saved is None or (fields["archive_code"] and saved["snapshot"] is None):
        material = _material(repo, base, head, fields["archive_code"])
    else:
        material = {k: saved[k] for k in keys}
        if not fields["archive_code"]:
            material.update(snapshot=None, hypothesis=None, hypothesis_source=None)
    require(digest is None or digest == material["patch_sha256"], "Quick receipt and patch differ")
    if hypothesis is not None:
        material.update(hypothesis=hypothesis, hypothesis_source="maintainer")
    row = dict(fields, **material)
    _validate(row, qid)
    return row


def prepare(repo, client, qid, *, ledger=None, line=None, hypothesis=None):
    """Resolve evidence afresh from the trusted issue ledger, workflow and local Git objects."""
    if ledger is None:
        ledger = list(cloud_quota.comments(client, cloud_queue.PATH))
    if line is None:
        line = _line(repo, client)
    return resolve(repo, client, identify(repo, qid, ledger, line), hypothesis=hypothesis)


def _validate(row, qid):
    require(isinstance(row, dict) and set(row) == {
            "id", "repo", "author_id", "contributor", "created_at", "base_commit", "candidate_commit",
            "patch_sha256", "consent", "public_credit", "archive_code", "snapshot", "hypothesis",
            "hypothesis_source", "result", "result_sha256", "run", "cases", "dataset", "seed", "tier",
            "request_sha256", "fingerprints"},
            "Unexpected Quick fields")
    require(valid_id(qid) and row["id"] == qid and row["tier"] == "quick"
            and type(row["seed"]) is int and row["seed"] == 42
            and all(paired._matches(cloud_client.SHA, row[k]) for k in ("base_commit", "candidate_commit"))
            and len({"0" * 40, row["base_commit"], row["candidate_commit"]}) == 3
            and all(paired._matches(paired._DIGEST, row[k]) for k in ("patch_sha256", "request_sha256", "result_sha256"))
            and number(row["result"]) > int(qid[1:])
            and number(row["consent"]) >= int(qid[1:]) and type(row["public_credit"]) is bool
            and isinstance(row["created_at"], str)
            and type(row["archive_code"]) is bool and row["archive_code"] == (row["snapshot"] is not None),
            "Invalid Quick record")
    if row["public_credit"]:
        require(number(row["author_id"]) and paired._matches(cloud_client.REPO, row["repo"])
                and paired._matches(improve_publish._LOGIN, row["contributor"])
                and row["repo"].lower() in (PROJECT, row["contributor"].lower() + "/hack-af"),
                "Verify public Quick contributor")
    else:
        require(all(row[k] is None for k in ("author_id", "contributor", "repo")), "Remove unapproved attribution")
    datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    fingerprints = row["fingerprints"]
    require(type(fingerprints) is list and len(fingerprints) <= MAX_FINGERPRINTS
            and all(paired._matches(paired._DIGEST, fp) for fp in fingerprints)
            and fingerprints == sorted(set(fingerprints)), "Invalid Quick change fingerprints")
    if row["run"] is not None:
        number(row["run"])
    if row["cases"] is not None:
        require(type(row["cases"]) is list and len(row["cases"]) == SIZE
                and all(isinstance(p, dict) and {"base_score", "candidate_score"} <= set(p) for p in row["cases"]),
                "Invalid Quick case rows")
        dataset, cases, _ = _scores([[p["base_score"], p["candidate_score"]] for p in row["cases"]])
        require(row["run"] and dataset == row["dataset"] and attempts.encode(row["cases"]) == attempts.encode(cases),
                "Incomplete Quick evidence")
    else:
        require(row["dataset"] is None, "Unknown legacy Quick dataset")
    if row["hypothesis"] is not None:
        attempts._line(row["hypothesis"])
        require(row["hypothesis_source"] == "maintainer" or
                (row["archive_code"] and row["hypothesis_source"] == "commit_subject"),
                "Missing hypothesis provenance")
    else:
        require(row["hypothesis_source"] is None, "Missing hypothesis")
    if row["archive_code"]:
        require(isinstance(row["snapshot"], str), "Expected a text patch")
        _check_patch(row["snapshot"].encode(), row["patch_sha256"])


def get(qid):
    from tools import experiment_archive
    require(valid_id(qid) and qid in REVIEWED and ARCHIVE.resolve(strict=True) == ARCHIVE,
            "Expected a reviewed Quick experiment")
    raw = experiment_archive._read(ARCHIVE / f"{qid}.json", LIMIT)
    require(sha256(raw).hexdigest() == REVIEWED[qid], "Unreviewed Quick evidence")
    row = paired._json(raw.decode())
    require(attempts.encode(row) == raw, "Noncanonical Quick evidence")
    _validate(row, qid)
    return row


def reviewed(check=False):
    if check:
        require(ARCHIVE.resolve(strict=True) == ARCHIVE and {p.name for p in ARCHIVE.iterdir()} - {"README.md"}
                == {f"{key}.json" for key in REVIEWED}, "Check Quick evidence and pins")
    for qid in sorted(REVIEWED):
        yield get(qid)


def stage(repo, client, ids, *, write=False, hypothesis=None):
    """One ledger scan per batch. Verify every request before creating any proposed record."""
    from tools import experiment_archive
    ids = list(dict.fromkeys(ids))
    require(ids and all(map(valid_id, ids)) and (hypothesis is None or len(ids) == 1),
            "Use valid Quick IDs and specify a hypothesis only for a single record")
    ledger = list(cloud_quota.comments(client, cloud_queue.PATH))
    line = _line(repo, client)
    pins, pending = {}, {}
    require(ARCHIVE.resolve(strict=True) == ARCHIVE, "Unexpected Quick archive")
    for qid in ids:
        row = prepare(repo, client, qid, ledger=ledger, line=line, hypothesis=hypothesis)
        raw = attempts.encode(row)
        require(len(raw) <= LIMIT, "Oversized Quick record")
        path = ARCHIVE / f"{qid}.json"
        if path.exists():
            require(experiment_archive._read(path, LIMIT) == raw, "Review conflicting evidence before a correction")
        else:
            pending[path] = raw
        pins[qid] = sha256(raw).hexdigest()
    if write:
        for path, raw in pending.items():
            with path.open("xb") as stream:
                stream.write(raw)
    return pins


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--write", action="store_true", help="Write proposed files without pinning or publishing")
    parser.add_argument("--hypothesis", help="Supply a reviewed correction for a single experimental hypothesis")
    args = parser.parse_args()
    try:
        print(json.dumps(stage(ROOT, improve_publish.GitHub(), args.ids, write=args.write,
                               hypothesis=args.hypothesis), indent=2))
    except (OSError, ValueError, KeyError, TypeError, improve_publish.PublishError):
        parser.error("Could not verify all Quick evidence. Check the comments, Actions run, Git objects and pins.")
