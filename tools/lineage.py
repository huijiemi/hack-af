"""Read first-parent history and public attribution from Git objects only."""
from __future__ import annotations

from pathlib import Path
import re
import unicodedata

from tools import revisions


def first_parent(repo: Path, start: str | None, tip: str) -> list[str]:
    """Return an inclusive oldest-first path. With no start, include the root."""
    last = revisions.commit(repo, tip)
    path = revisions._git(repo, "rev-list", "--first-parent", last, "--").decode().splitlines()
    if (not path or revisions.parents(repo, path[-1])
            or revisions._git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false"):
        raise ValueError("History requires a full Git clone. Fetch the complete history first.")
    first = revisions.commit(repo, start) if start is not None else path[-1]
    if first not in path:
        raise ValueError("Start commit is outside the tip's first-parent history")
    return list(reversed(path[:path.index(first) + 1]))


def _plain(value: str, limit: int) -> str:
    """Single-line text for JSON. Renderers must still escape their own markup."""
    value = unicodedata.normalize("NFC", value)
    words = "".join(c if c.isprintable() else " " for c in value).split()
    # Even a subject or an author *name* can include an address.
    text = " ".join("[redacted]" if "@" in w[1:] else w for w in words)
    return text if len(text) <= limit else text[:limit - 1] + "…"


_PR = re.compile(r"(?:\b(?:pull request|PR)\s*:?\s*|\()#([1-9][0-9]{0,9})\b", re.I)
_PR_LINE = re.compile(r"^PR:[ \t]*(.*)$", re.I | re.M)
_COAUTHOR = re.compile(r"^Co-authored-by:[ \t]*([^<\r\n]+)", re.I | re.M)


def metadata(repo: Path, oid: str) -> dict:
    """Credit the integration commit and its newly reachable side commits once."""
    oid = revisions.commit(repo, oid)
    parents = revisions.parents(repo, oid)
    # Excluding the first parent also excludes everything merged on earlier PRs.
    # With --topo-order the integration commit is first, even under clock skew.
    revs = [oid, "^" + parents[0]] if parents else [oid]
    raw = revisions._git(repo, "log", "--topo-order", "--no-show-signature", "--no-notes",
                         "--encoding=UTF-8", "-z",
                         "--format=%cI%x00%an%x00%s%x00%b%x00%(trailers:only,unfold)",
                         *revs, "--")
    fields = raw.decode("utf-8", errors="replace").split("\0")
    if not raw or fields.pop() or len(fields) % 5:
        raise ValueError("Malformed Git attribution data")
    names = {}
    prs = {}
    for offset in range(0, len(fields), 5):
        _, author, subject, body, trailers = fields[offset:offset + 5]
        for value in [author, *_COAUTHOR.findall(trailers)]:
            name = _plain(value, 100)
            if name:
                names.setdefault(name.casefold(), name)
        # A bare issue number (e.g. "Fixes #52") is not necessarily a PR.
        for number in _PR.findall(subject):
            prs[int(number)] = None
        for line in _PR_LINE.findall(subject + "\n" + body):
            for number in re.findall(r"#([1-9][0-9]{0,9})\b", line):
                prs[int(number)] = None
    return {"commit": oid, "parents": parents, "date": fields[0],
            "subject": _plain(fields[2], 180), "contributors": list(names.values()),
            "prs": list(prs)}
