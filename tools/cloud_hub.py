"""One project-funded Harbor comparison. Never run the contributor's code here."""
from __future__ import annotations

import asyncio
from importlib.metadata import version
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from tools import cloud_task, evidence, improve_contract, paired, tiers, trial_archive, trial_links
from tools.experiment_archive import submission_digest

TIMEOUT = {"quick": 25 * 60, "full": 30 * 60}
POLL = 10


class QuickHubError(ValueError):
    """Public diagnostic with only a fixed stage and an optional canonical job UUID."""

    def __init__(self, message, *, submission_possible=True, job_id=None):
        super().__init__(message)
        self.submission_possible = submission_possible
        self.job_id = job_id


def _check(ok):
    if not ok:
        raise ValueError("Unexpected sponsored comparison evidence")


def _sdk():
    _check(version("harbor") == "0.31.0" and version("harbor-framework-client") == "0.11.0")
    from harbor.api.client import api_base_url
    from harbor.publisher.packager import Packager
    from harbor.publisher.publisher import Publisher
    from harbor_client.jobs.types.submit_job_request_config import SubmitJobRequestConfig
    from harbor_client.validation import DEFAULT_BASE_URL

    _check(api_base_url() == DEFAULT_BASE_URL)
    return Publisher(), Packager.compute_content_hash, SubmitJobRequestConfig.model_validate


def _read(path):
    return paired._json(path.read_text(encoding="utf-8"))


def _inputs(task, base, candidate, submission_sha256, tier):
    _check(not task.is_symlink() and task.is_dir())
    files = set()
    for path in task.rglob("*"):
        _check(not path.is_symlink())
        if not path.is_dir():
            _check(path.is_file() and path.stat().st_nlink == 1)
            files.add(path)
    _check((task / "task.toml").read_bytes() == cloud_task._config(base, candidate, submission_sha256, tier)
           and (task / "solution/solve.sh").read_bytes() == cloud_task._ORACLE)
    pin = _read(task / "environment/base.json")
    _check(pin["base_commit"] == base and (pin["tier"], pin["limit"], pin["seed"]) == (tier, tiers.SIZES[tier], 42)
           and type(pin["limit"]) is int and type(pin["seed"]) is int
           and paired._matches(paired._DIGEST, pin["submission_sha256"])
           and pin["submission_sha256"] != submission_sha256)
    proposal = improve_contract.collect(task / "solution/proposal", base)
    _check(submission_digest(proposal) == submission_sha256)
    return files, pin["submission_sha256"], proposal


async def _publish(publisher, task, owner, key, digest, metadata):
    # The temporary package has a server-assigned name, distinct from task.toml.
    result = await publisher.publish_task(task, temporary_key=key, organization=owner.name,
                                          visibility="private")
    org, name = result.name.split("/")
    _check(org == owner.name and name and result.content_hash == digest and not result.tags)
    # The publisher itself reads this endpoint for temporary packages. Access
    # management endpoints may require additional organization privileges.
    remote = await publisher._api.packages.get_version(organization_name=org, name=name, ref="sha256:" + digest)
    _check(remote.visibility == "private" and remote.organization_name == org
           and remote.package_id and remote.archive_path == result.archive_path
           and remote.task_name == name and remote.type == "task" and remote.yanked_at is None
           and remote.content_hash == digest and all(remote.metadata[k] == v for k, v in metadata.items()))
    return result.name


def _sponsored_task(config):
    task, = config["tasks"]
    agent, = config["agents"]
    _check(trial_links.original(config) and not config.get("datasets")
           and not task.get("git_url") and not task.get("path") and agent["name"] == "oracle"
           and not any(agent.get(k) for k in ("secrets", "model_name", "import_path", "source")))
    return task


async def _completed(client, job_id, owner_id, package, digest, tier):
    while True:
        job = (await client.jobs.get(job_id=job_id)).job
        _check(job.id == job_id and job.organization_id == owner_id and job.is_hosted is True
               and job.state in ("finished", "queued", "running"))
        if job.state == "finished":
            break
        await asyncio.sleep(POLL)
    task = _sponsored_task(job.config)
    _check(job.finished_at and job.n_errors == job.n_retries == 0
           and job.rollouts.n_total == job.rollouts.n_finished == 1
           and task["name"] == package and task["ref"] == "sha256:" + digest)
    trial_id = None
    async for row in client.trials.list(job_id=job_id, page_size="2"):
        _check(trial_id is None and row.job_id == job_id)
        trial_id = trial_links.identifier(row.id)
    _check(trial_id)
    trial = (await client.trials.get(trial_id=trial_id)).trial
    # The SDK includes the current attempt itself in retry_ids on hosted runs.
    _check(trial.id == trial_id and trial.job_id == job_id and trial.state == "finished"
           and trial.finished_at and trial.retry_ids in ([], [trial_id]) and trial.error_type is None
           and trial.storage_error is None and trial.artifacts.get("archive")
           and trial.task.name in (package, cloud_task.task_name(tier))
           and trial.task.digest in (digest, "sha256:" + digest)
           and trial.agent.name == "oracle" and not trial.model.name)
    return trial


def _job_name(tier, request_id):
    return f"hack-af-{tier}-{request_id}"


async def _reconcile(organization, name, job_id):
    publisher, _, _ = _sdk()
    async with publisher._api as client:
        owner = await client.organizations.get_by_name(name=organization)
        _check(owner.name == organization and trial_links.identifier(owner.id))
        if job_id is None:
            # A lost submit response (or runner) leaves no receipt. Never retry
            # submission as a lookup. Only one exact match can resolve the slot.
            async for row in client.jobs.list(organization_id=owner.id, name=name):
                if row.name == name:
                    _check(job_id is None and row.organization_id == owner.id and row.is_hosted is True)
                    job_id = trial_links.identifier(row.id)
            _check(job_id is not None)
        job = (await client.jobs.get(job_id=job_id)).job
        _check(job.id == job_id and job.name == name and job.organization_id == owner.id
               and job.is_hosted is True and job.config.get("job_name", name) == name)
        task = _sponsored_task(job.config)
        _check(re.fullmatch(re.escape(organization) + r"/[^/]+", task["name"])
               and re.fullmatch(r"sha256:[0-9a-f]{64}", task["ref"]))
        if job.state in ("queued", "running", "paused", "cancelling"):
            return "running"
        _check(job.finished_at and job.rollouts.n_total == 1)
        if job.state == "cancelled":
            return "cancelled"
        _check(job.state == "finished" and job.rollouts.n_finished == 1)
        return "failed" if job.n_errors else "finished"


def reconcile(*, organization: str, request_id: str, job_id: str | None = None, tier="quick") -> str:
    """Read job state once, without submitting, retrying or claiming a verified score."""
    async def lookup():
        async with asyncio.timeout(60):
            return await _reconcile(organization, _job_name(tier, request_id), job_id)

    try:
        _check(tier in TIMEOUT and organization == "zhoubay" and paired._matches(r"[1-9][0-9]{0,19}", request_id)
               and os.environ.get("HARBOR_API_KEY", "").strip())
        if job_id is not None:
            trial_links.identifier(job_id)
        return asyncio.run(lookup())
    except Exception:
        # An absent, ambiguous or unverifiable job cannot free capacity.
        return "unknown"


def _lock(lock, package, digest, candidate):
    task = lock["task"]
    _check(trial_links.original(lock) and task["digest"] in (digest, "sha256:" + digest)
           and task.get("version") in (None, "0.1.0-g" + candidate) and not task.get("git_url"))
    if task["type"] == "package":
        _check(task["name"] == package and not task.get("path"))
        return None
    # Harbor may materialize the pinned package in its own /tmp/.../task directory.
    # This label is only compared, never used to open any local file.
    _check(task["type"] == "local" and task["name"] == "task" and task["path"].endswith("/task"))
    return task["path"]


def _result(result, trial, package, digest, path, tier):
    config = result["config"]
    _check(trial_links.original(config) and trial_links.original(result)
           and result["id"] == trial.id and config["job_id"] == result.get("job_id", trial.job_id) == trial.job_id
           and result["task_name"] in (package, cloud_task.task_name(tier)) and result["finished_at"]
           and result["exception_info"] is None and result["reward_valid"] is True
           and result["verifier_environment_mode"] == "separate")
    identity, task = result["task_id"], config["task"]
    for item in (identity, task):
        _check(not item.get("git_url") and item.get("path") == path)
    if path:
        _check(all(not item.get("name") and not item.get("ref") for item in (identity, task)))
    else:
        _check(f"{identity['org']}/{identity['name']}" == task["name"] == package
               and all(item.get("ref") in (None, "sha256:" + digest) for item in (identity, task)))
    reward = result["verifier_result"]["rewards"]["reward"]
    _check(paired._numeric(reward))
    return reward


def _metrics(report, base, baseline, submission, reward, tier):
    limit = tiers.SIZES[tier]
    version_name, cases = evidence.panel(limit)
    _check(report["base_commit"] == base and report["official"] is False
           and report["split"] == "development" and report["dataset"] == version_name
           and type(report["seed"]) is int and report["seed"] == 42
           and type(report["total_cases"]) is int and report["total_cases"] == limit)
    pairs = [{"id": name} for name, _ in cases]
    for side, expected in (("base", baseline), ("candidate", submission)):
        data = report[side]
        rows = data["cases"]
        _check(data["submission_sha256"] == expected and isinstance(rows, list) and len(rows) == limit)
        for row, pair in zip(rows, pairs, strict=True):
            _check(row["id"] == pair["id"] and paired._numeric(row["score"])
                   and (row["status"] == "ok" or row["status"] in paired._FAILURES and row["score"] == 0))
            pair[side + "_score"] = row["score"]
            pair[side + "_status"] = row["status"]
    for pair in pairs:
        pair["delta"] = pair["candidate_score"] - pair["base_score"]
    # Derive every cumulative row from the same verified pairs as the final score.
    groups = tiers.breakdown(pairs)["cumulative"]
    last = groups[-1]
    for side in ("base", "candidate"):
        data = report[side]
        _check(paired._numeric(data["mean_tm_fixed"]) and data["mean_tm_fixed"] == last[side]
               and paired._numeric(data["valid_rate"]) and data["valid_rate"] == last[side + "_valid"] / limit)
    _check(type(report["delta"]) in (int, float) and report["delta"] == last["delta"]
           and paired._numeric(report["reward"]) and report["reward"] == reward
           and reward == improve_contract.reward(last["base"], last["candidate"],
                                                last["base_valid"] / limit, last["candidate_valid"] / limit))
    panels = [dict(limit=g["total_cases"], base_mean=g["base"], candidate_mean=g["candidate"],
                   delta=g["delta"], base_valid=g["base_valid"], candidate_valid=g["candidate_valid"],
                   win=g["wins"], tie=g["ties"], loss=g["losses"]) for g in groups]
    if tier == "quick":
        quick = {k: v for k, v in panels[0].items() if k != "limit"}
        if quick["base_valid"] == quick["candidate_valid"] == limit:
            quick["scores"] = [[p["base_score"], p["candidate_score"]] for p in pairs]
        return quick
    return {"panels": panels}


async def _verify(client, trial, package, digest, base, candidate, baseline, submission, proposal, progress, tier):
    with TemporaryDirectory(prefix="cloud-trial-") as tmp:
        archive, folder = Path(tmp) / "trial.tar.gz", Path(tmp) / "raw"
        await trial_archive.download_archive(client, trial.id, archive)
        trial_archive.extract_trial(archive, folder)
        progress["stage"] = "validation"
        locks = [trial.lock] if trial.lock is not None else []
        if (folder / "lock.json").exists():
            locks.append(_read(folder / "lock.json"))
        path, = {_lock(lock, package, digest, candidate) for lock in locks}
        reward = _result(_read(folder / "result.json"), trial, package, digest, path, tier)
        if trial.result is not None:
            _check(_result(trial.result, trial, package, digest, path, tier) == reward)
        if trial.rewards is not None:
            _check(paired._numeric(trial.rewards["reward"]) and trial.rewards["reward"] == reward)
        _check(improve_contract.collect(folder / trial_archive.PROPOSAL, base) == proposal)
        report = _read(folder / "verifier/improvement.json")
        return _metrics(report, base, baseline, submission, reward, tier)


async def _run(task, organization, request_id, base, candidate, submission, progress, tier):
    files, baseline, proposal = _inputs(task, base, candidate, submission, tier)
    publisher, content_hash, make_config = _sdk()
    # Harbor 0.31's Publisher owns its client. Close and reuse that same session.
    async with publisher._api as client:
        digest, packed = content_hash(task)
        _check(paired._matches(paired._DIGEST, digest) and set(packed) == files)
        progress["stage"] = "publish"
        owner = await client.organizations.get_by_name(name=organization)
        _check(owner.name == organization and trial_links.identifier(owner.id))
        # Preserve one idempotency key per comment, even if the tier or branch changes.
        key = uuid5(NAMESPACE_URL, "https://github.com/zhoubay/hack-af/quick/" + request_id)
        metadata = dict(base_commit=base, candidate_commit=candidate, candidate_submission_sha256=submission)
        package = await _publish(publisher, task, owner, uuid5(key, "package"), digest, metadata)
        progress["stage"] = "job"
        config = make_config(dict(job_name=_job_name(tier, request_id),
                                  tasks=[dict(name=package, ref="sha256:" + digest)],
                                  agents=[dict(name="oracle", secrets=[])], credential_mode="gateway",
                                  n_attempts=1, n_concurrent_trials=1, retry=dict(max_retries=0)))
        # Once the request may have crossed the network, even a timeout or
        # malformed receipt requires read-only reconciliation before release.
        progress["submission_possible"] = True
        submitted = await client.jobs.submit(config=config, organization_id=owner.id,
                                             idempotency_key=str(key), relay_inference=False)
        job_id = progress["job_id"] = trial_links.identifier(submitted.job_id)
        progress["stage"] = "receipt"
        _check(submitted.n_trials in (None, 1) and not submitted.selected_secrets
               and (submitted.owner_organization is None or submitted.owner_organization.id == owner.id))
        trial = await _completed(client, job_id, owner.id, package, digest, tier)
        progress["stage"] = "archive"
        scores = await _verify(client, trial, package, digest, base, candidate, baseline, submission,
                               proposal, progress, tier)
        return dict(scores, job_id=job_id, trial_id=trial.id, task_digest=digest)


def run(task: Path, *, organization: str, request_id: str, base: str,
        candidate: str, submission_sha256: str, tier="quick") -> dict:
    """Return verified development metrics for feedback only. No credentials enter the trial."""
    if (tier not in TIMEOUT or organization != "zhoubay" or not paired._matches(r"[1-9][0-9]{0,19}", request_id)
            or not all(improve_contract._oid(x) and x != "0" * 40 for x in (base, candidate))
            or base == candidate or not paired._matches(paired._DIGEST, submission_sha256)):
        raise QuickHubError("Invalid sponsored request identity", submission_possible=False)
    # Publisher resolves the environment first. Never let it fall back to a user's CLI login.
    if not os.environ.get("HARBOR_API_KEY", "").strip():
        raise QuickHubError("Missing project Harbor credential", submission_possible=False)
    progress = {"stage": "preflight", "submission_possible": False}

    async def limited():
        async with asyncio.timeout(TIMEOUT[tier]):
            return await _run(task.absolute(), organization, request_id, base, candidate, submission_sha256,
                              progress, tier)

    try:
        return asyncio.run(limited())
    except TimeoutError:
        problem = f"Harbor {tier} check timed out. A submitted job may still be running."
    except Exception:
        problem = f"Could not complete and verify the Harbor {tier} check."
    # Only the canonical job UUID may leave the API error boundary.
    job = " Job " + progress["job_id"] + "." if "job_id" in progress else ""
    raise QuickHubError(f"[{progress['stage']}] {problem}{job} Check Hub before resubmitting.",
                        submission_possible=progress["submission_possible"],
                        job_id=progress.get("job_id")) from None
