"""Render public standings, contributor profiles and PR links from audited results."""
import argparse
from html import escape
import json
from pathlib import Path
import re
from string import Template
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import leaderboard_profiles, trial_links


def _revision(oid):
    return f"<code>{escape(oid[:12])}</code>"


def _contributors(row, profiles):
    # Display names in Git history are neither unique nor necessarily public.
    people = {}
    for profile in profiles.get(row["commit"], []):
        login = profile.get("login")
        name = " ".join((profile.get("name") or "").split())
        if "@" in name:
            name = ""
        if login is None and name:
            people.setdefault((None, name), escape(name))
        elif (isinstance(login, str) and len(login) <= 39
              and re.fullmatch(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*", login)):
            label = escape(name or f"@{login}")
            people.setdefault(login.lower(),
                              f'<a href="https://github.com/{login}" title="@{login}">{label}</a>')
    return ", ".join(people.values())


def _pulls(row):
    numbers = dict.fromkeys(pr for pr in row["prs"] if type(pr) is int and pr > 0)
    return ", ".join(f'<a href="https://github.com/{trial_links.PROJECT}/pull/{pr}">#{pr}</a>'
                     for pr in numbers)


def _panel(panel, size, featured, profiles):
    name = escape(panel["panel"])
    label = "Featured configuration" if panel["panel"] == featured else "Configuration"
    rows = []
    for row in panel["rows"]:
        rank = row["rank"]
        place = "Unranked" if rank is None else f"#{rank:d}"
        rows.append(
            f'<tr><th scope="row">{place}</th>'
            f'<td class="people">{_contributors(row, profiles) or "—"}</td>'
            f'<td class="prs">{_pulls(row) or "—"}</td>'
            f'<td data-label="Revision">{_revision(row["commit"])}</td>'
            f'<td data-label="Mean TM-score">{row["score"]:.7f}</td>'
            f'<td data-label="Valid cases">{row["valid_cases"]:,} / {size:,}</td></tr>'
        )
    return f"""
    <div class="scroll" tabindex="0">
      <table>
        <caption>{label} <code>{name}</code></caption>
        <thead><tr><th>Rank</th><th>Contributors</th><th>PR</th><th>Revision</th>
          <th>Mean TM-score</th><th>Valid cases</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </div>"""


def render(board, *, github=False):
    """Use the existing record selection, panel order within tiers and competition ranks."""
    record = board["record_board"]
    best = record["best"]
    featured = record["panel"]
    profiles = leaderboard_profiles.load(board, github=github)
    credit = " · ".join(filter(None, (_contributors(best, profiles), _pulls(best)))) if best else ""
    controls, sections = [], []
    for tier in sorted(board["tiers"], key=lambda item: -item["total_cases"]):
        key, size = escape(tier["tier"]), tier["total_cases"]
        checked = " checked" if key == "full" else ""
        controls.append(
            f'<input type="radio" name="tier" id="{key}"{checked}>'
            f'<label for="{key}">{key.title()} <span>{size:,}</span></label>'
        )
        panels = sorted(tier["panels"], key=lambda panel: panel["panel"] != featured)
        tables = "".join(_panel(panel, size, featured, profiles) for panel in panels)
        if not tables:
            tables = f'<p class="empty">No results registered for the {size:,}-case tier yet.</p>'
        sections.append(f'<section aria-labelledby="{key}-title" class="{key}">'
                        f'<h2 id="{key}-title">{key.title()} · {size:,} cases</h2>{tables}</section>')

    template = Template(Path(__file__).with_suffix(".html").read_text(encoding="utf-8"))
    return template.substitute(
        snapshot=_revision(board["tip"]) if board["tip"] else "—",
        cases=f'{record["total_cases"]:,}',
        score=f'{best["score"]:.7f}' if best else "—",
        winner=_revision(best["commit"]) if best else "Awaiting a valid result",
        credit=f'<div class="credit">{credit}</div>' if credit else "",
        panel=escape(featured),
        controls="\n".join(controls),
        sections="\n".join(sections),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--github", action="store_true", help="Resolve additional profiles using GitHub")
    args = parser.parse_args()
    board = json.loads(args.report.read_text(encoding="utf-8"))
    sys.stdout.buffer.write(render(board, github=args.github).encode("utf-8"))
