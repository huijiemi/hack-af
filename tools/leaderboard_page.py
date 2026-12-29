"""Publish only the standings from the audited leaderboard, never the private report."""
from html import escape
import json
from pathlib import Path
from string import Template
import sys


def _revision(oid):
    return f"<code>{escape(oid[:12])}</code>"


def _panel(panel, size, featured):
    name = escape(panel["panel"])
    label = "Featured configuration" if panel["panel"] == featured else "Configuration"
    rows = []
    for row in panel["rows"]:
        rank = row["rank"]
        place = "Unranked" if rank is None else f"#{rank:d}"
        rows.append(
            f'<tr><th scope="row">{place}</th><td>{_revision(row["commit"])}</td>'
            f'<td>{row["score"]:.7f}</td><td>{row["valid_cases"]:,} / {size:,}</td></tr>'
        )
    return f"""
    <div class="scroll" tabindex="0">
      <table>
        <caption>{label} <code>{name}</code></caption>
        <thead><tr><th>Rank</th><th>Revision</th><th>Mean TM-score</th><th>Valid cases</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </div>"""


def render(board):
    """Use the existing record selection, panel order within tiers and competition ranks."""
    record = board["record_board"]
    best = record["best"]
    featured = record["panel"]
    controls, sections = [], []
    for tier in sorted(board["tiers"], key=lambda item: -item["total_cases"]):
        key, size = escape(tier["tier"]), tier["total_cases"]
        checked = " checked" if key == "full" else ""
        controls.append(
            f'<input type="radio" name="tier" id="{key}"{checked}>'
            f'<label for="{key}">{key.title()} <span>{size:,}</span></label>'
        )
        panels = sorted(tier["panels"], key=lambda panel: panel["panel"] != featured)
        tables = "".join(_panel(panel, size, featured) for panel in panels)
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
        panel=escape(featured),
        controls="\n".join(controls),
        sections="\n".join(sections),
    )


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as report:
        sys.stdout.buffer.write(render(json.load(report)).encode("utf-8"))
