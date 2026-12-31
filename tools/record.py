"""Fill the generated figures on index.html and llms.txt from GitHub's record of my upstream pull requests.

python3 tools/record.py render                     # rewrite the pages from data/record.json and data/contributions.json
python3 tools/record.py update                     # fetch the record from GitHub search first, then render

Inputs:
  data/record.json         every PR opened in other people's public projects: merged, open, closed unmerged, with
                           its timestamps. Written by `update`. No titles or stars, so a quiet hour changes nothing.
  data/contributions.json  hand-kept: each merged PR's theme and kind, the judge failure modes, and short project names.

In index.html each figure sits between <!--g:name--> and <!--/g:name-->; render replaces only what is inside.
In llms.txt the figure lines are found by their opening words, so the file stays free of markers.

Refuses to write, and exits 3, when a merged PR has no theme or kind: the page waits for a person to classify it.
`--issue-body FILE` writes that list as Markdown, for the workflow to post as an issue. Any other doubt exits 1.
Standard library only.
"""
import argparse
import html
import json
import os
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
RECORD, DATA = ROOT / "data" / "record.json", ROOT / "data" / "contributions.json"
INDEX, LLMS = ROOT / "index.html", ROOT / "llms.txt"
TZ = ZoneInfo("America/New_York")  # dates on the page are New York dates
AUTHOR = "davidcelekli"
SEARCH = f"author:{AUTHOR} type:pr is:public -user:davidcelekli -user:rudycelekli -repo:espocrm/cla"
STATES = {"merged": "is:merged", "open": "is:open", "closed": "is:closed is:unmerged"}
HOLD = 3
class Hold(Exception):
    """Merged PRs that nobody has classified yet."""

    def __init__(self, missing):
        super().__init__(f"{len(missing)} merged PR(s) need a theme and kind in data/contributions.json")
        self.missing = missing


# ---------- what each merged PR's description shows ----------
# Keyword rules behind three figures in workpaper A. Each figure is a lower bound: a description can show the thing
# in words these rules don't catch. Stored per PR in data/record.json, so a change of rule shows in the diff.
FAIL = re.compile(r"\b(fail\w*|falh\w*|vermelh\w*|red)\b", re.I)
OLD = re.compile(r"\b(main|master|develop|dev)\b|original (source|code)|old (code|parser|component|mapping|rule)|previous (code|version|csv)|"
                 r"before (the|this) (fix|change)|without (the|this) (fix|change|follow-up)|unfixed|unpatched|sem o conserto|c[oó]digo antigo|antes d[ao] (conserto|corre[cç][aã]o)", re.I)
HAND = re.compile(r"\b(worked out|computed|calculated|checked|summed|derived|counted|added up|written out)( \w+){0,3} by hand|"
                  r"hand[- ](computed|calculated|checked|worked|summed|derived)|central differences?|closed[- ]form|"
                  r"computed (independently|separately)|(calculad|conferid|somad)[oa]s? (à|a) m[aã]o", re.I)
NOT_FIRST = re.compile(r"same (way|tests?|failures?)?\s*(on|in|as)|also fail|already fail|not installed|on my (machine|mac)|this mac|pre-?existing|"
                       r"as an? (fail|pass)|unrelated|environment|ambiente|mesmas? (na|da)|n[aã]o ficou verde|flaky", re.I)
AI = re.compile(r"AI[- ]assist|assisted by AI|AI assistance|Claude|feito com (ajuda|aux[ií]lio) d[ae] IA|com ajuda de IA|assistido por IA|aux[ií]lio de IA", re.I)


def lines(body):
    return re.split(r"(?<=[.!?])\s+|\n", body or "")


def checks(body):
    """Which of the page's three keyword checks a PR description passes. Each is a lower bound: a description can
    show the thing in words these rules don't catch."""
    out = []
    if any(FAIL.search(l) and OLD.search(l) and not NOT_FIRST.search(l) for l in lines(body)):
        out.append("fails_first")
    if any(not re.search(r"\b(not|never|n[aã]o)\b[^.\n]{0,25}$", (body or "")[:m.start()]) for m in HAND.finditer(body or "")):
        out.append("hand_checked")
    if AI.search(body or ""):
        out.append("ai_disclosed")
    return out


# ---------- fetching ----------

def rest(path):
    """GET from GitHub's REST API without a token. Search under the Actions token, REST or GraphQL, returned only a
    fraction of these public pull requests (0 of 127 merged, 47 of 210 open on 23 Dec 2026), while an anonymous
    search returns them all. The three searches a run makes fit the anonymous limit of 10 a minute.
    Retries once on a timeout, a server error or the rate limit."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "workpapers-record", "X-GitHub-Api-Version": "2022-11-28"}
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(urllib.request.Request("https://api.github.com" + path, headers=headers), timeout=60) as reply:
                return json.load(reply)
        except (TimeoutError, OSError) as error:  # urllib's HTTP and network errors are OSErrors
            code = getattr(error, "code", 500)
            if attempt == 2 or code not in (403, 429) and code < 500:
                raise
            time.sleep(61 if code in (403, 429) else 5)


def fetch(get=None):
    """{'merged'|'open'|'closed': [search item]}, every page read, or exit. The query already excludes private repos."""
    get = get or rest
    found = {}
    for state, qualifier in STATES.items():
        items, page = {}, 1
        while True:
            data = get("/search/issues?" + urllib.parse.urlencode({"q": f"{SEARCH} {qualifier}", "sort": "created", "order": "asc", "per_page": 100, "page": page}))
            if data.get("incomplete_results"):
                sys.exit(f"{state}: GitHub search timed out; nothing written")
            items.update({i["html_url"]: i for i in data["items"]})
            if len(data["items"]) < 100 or len(items) >= data["total_count"]:
                break
            page += 1
        if len(items) != data["total_count"]:
            sys.exit(f"{state}: read {len(items)} of {data['total_count']}; nothing written")
        found[state] = list(items.values())
    return found


def to_record(found):
    record, titles = {}, {}
    for state in STATES:
        rows = []
        for n in found[state]:
            repo = n["html_url"].split("https://github.com/", 1)[1].rsplit("/pull/", 1)[0]
            key = f"{repo}#{n['number']}"
            titles[key] = n["title"]
            row = {"pr": key, "created": n["created_at"]}
            if state == "merged":
                row["merged"] = n["pull_request"]["merged_at"]
                row["checks"] = checks(n.get("body"))
            if state == "closed":
                row["closed"] = n["closed_at"]
            rows.append(row)
        record[state] = sorted(rows, key=lambda r: r["pr"].lower())
    return record, titles


def check_against(old, new):
    """A merge can't be undone, so fewer merges than last time means search is lagging, not that the record shrank."""
    lost = {r["pr"] for r in old["merged"]} - {r["pr"] for r in new["merged"]}
    if lost:
        sys.exit(f"merged PRs missing from search, nothing written: {', '.join(sorted(lost))}")


def dump_record(record):
    """One PR per line, so a new merge is a one-line diff."""
    parts = []
    for state in STATES:
        rows = ",\n".join(f"  {json.dumps(r, ensure_ascii=False)}" for r in record[state])
        parts.append(f' "{state}": [\n{rows}\n ]')
    return "{\n" + ",\n".join(parts) + "\n}\n"


# ---------- figures ----------

def when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def day(d):
    return d.astimezone(TZ).date()


def date_range(first, last, dash, month_style):
    """'10–22 Dec 2026'; across months '28 Dec – 3 Jan 2027' style, years shown where they differ."""
    month = (lambda d: f"{d:%b}") if month_style == "short" else (lambda d: f"{d:%B}")
    if (first.year, first.month) == (last.year, last.month):
        joiner = dash if len(dash) == 1 else f" {dash} "
        return f"{first.day}{joiner}{last.day} {month(last)} {last.year}"
    start = f"{first.day} {month(first)}" + (f" {first.year}" if first.year != last.year else "")
    return f"{start} {dash} {last.day} {month(last)} {last.year}"


def projects(keys):
    return {k.split("#")[0] for k in keys}


def figures(record, data):
    """Every generated value, computed from the record and the hand-kept data. Raises Hold for unclassified merges."""
    merged = [r["pr"] for r in record["merged"]]
    missing = [k for k in merged if not {"theme", "kind"} <= set(data["prs"].get(k, {}))]
    if missing:
        raise Hold(missing)
    themes = {t["id"]: t for t in data["themes"]}
    for k in merged:
        if data["prs"][k]["theme"] not in themes or data["prs"][k]["kind"] not in data["kinds"]:
            sys.exit(f"{k}: unknown theme or kind in data/contributions.json")
    merged_set = set(merged)
    for t in data["themes"]:
        for k in t["examples"]:
            if k not in merged_set or data["prs"][k]["theme"] != t["id"]:
                sys.exit(f"example {k} for '{t['name']}' is not a merged PR of that theme")
    for m in data["judge_modes"]:
        for k in m["merged"]:
            if k not in merged_set:
                sys.exit(f"judge mode '{m['name']}' lists {k} as merged, but it is not")

    everything = record["merged"] + record["open"] + record["closed"]
    created = [day(when(r["created"])) for r in everything]
    events = [when(r[f]) for r in everything for f in ("created", "merged", "closed") if f in r]
    asof = day(max(events))
    first, last = min(created), max(created)
    hours = [(when(r["merged"]) - when(r["created"])).total_seconds() / 3600 for r in record["merged"]]
    decided = len(merged) + len(record["closed"])
    per_project = {}
    for k in merged:
        per_project[k.split("#")[0]] = per_project.get(k.split("#")[0], 0) + 1
    rows = [(t, [k for k in merged if data["prs"][k]["theme"] == t["id"]]) for t in data["themes"]]
    judge_projects = projects(k for m in data["judge_modes"] for k in m["merged"])
    return {
        "asof": f"{asof.day} {asof:%b} {asof.year}",
        "asof_long": f"{asof.day} {asof:%B} {asof.year}",
        "opened": len(everything),
        "opened_range": date_range(first, last, "–", "short"),
        "opened_range_ascii": date_range(first, last, "-", "short"),
        "opened_range_long": date_range(first, last, "to", "long"),
        "merged": len(merged),
        "merged_projects": len(projects(merged)),
        "closed": len(record["closed"]),
        "closed_projects": len(projects(r["pr"] for r in record["closed"])),
        "open": len(record["open"]),
        "open_projects": len(projects(r["pr"] for r in record["open"])),
        "decided": decided,
        "decided_pct": f"{round(100 * len(merged) / decided)}%",
        "median_hours": f"{statistics.median(hours):.1f}",
        "within_day": sum(h < 24 for h in hours),
        "slowest_days": f"{max(hours) / 24:.1f}",
        "fails_first": sum("fails_first" in r.get("checks", []) for r in record["merged"]),
        "hand_checked": sum("hand_checked" in r.get("checks", []) for r in record["merged"]),
        "ai_disclosed": sum("ai_disclosed" in r.get("checks", []) for r in record["merged"]),
        "single_merge_projects": sum(n == 1 for n in per_project.values()),
        "kinds": {kind: sum(data["prs"][k]["kind"] == kind for k in merged) for kind in data["kinds"]},
        "theme_rows": rows,
        "ai_prs": sum(len(keys) for _, keys in rows[:3]),
        "money_prs": sum(len(keys) for _, keys in rows[3:6]),
        "modes": len(data["judge_modes"]),
        "judge_projects": len(judge_projects),
        "by_day": by_day(everything, record["merged"], first, asof),
    }


def by_day(everything, merged, first, last):
    """[(date, opened so far, merged so far)] for each New York day from the first PR to the last event."""
    from datetime import timedelta
    opened = sorted(day(when(r["created"])) for r in everything)
    done = sorted(day(when(r["merged"])) for r in merged)
    out, d = [], first
    while d <= last:
        out.append((d, sum(x <= d for x in opened), sum(x <= d for x in done)))
        d += timedelta(days=1)
    return out


# ---------- index.html ----------

def link(key, labels):
    repo, number = key.split("#")
    if repo not in labels:
        sys.exit(f"no short name for {repo} in data/contributions.json labels")
    return f'<a class="pr" href="https://github.com/{repo}/pull/{number}">{html.escape(labels[repo])} #{number}</a>'


def block(lines, indent):
    """Inner text of a block marker: each line on its own row, closing marker back at the parent's indent."""
    return "".join(f"\n{indent}  {line}" for line in lines) + f"\n{indent}"


def nice_step(top, lines=4):
    raw = top / lines
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if step >= raw:
            return step
    return 1000 * round(raw / 1000 + 0.5)


def growth_chart(f):
    """Opened and merged so far, by day: an inline SVG the page styles, with the numbers in its label."""
    days = f["by_day"]
    w, h, l, r, t, b = 480, 250, 40, 92, 14, 30
    top = max(o for _, o, _ in days)
    step = nice_step(top)
    ymax = step * -(-top // step)
    x = lambda i: l + (w - l - r) * (i / max(len(days) - 1, 1))
    y = lambda v: t + (h - t - b) * (1 - v / ymax)
    parts = []
    for v in range(0, ymax + 1, step):
        parts.append(f'<line class="grid" x1="{l}" x2="{w - r}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                     f'<text class="tick" x="{l - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    for series, cls in ((1, "opened"), (2, "merged")):
        pts = " ".join(f"{x(i):.1f},{y(d[series]):.1f}" for i, d in enumerate(days))
        if cls == "merged":
            parts.append(f'<polygon class="area" points="{x(0):.1f},{y(0):.1f} {pts} {x(len(days) - 1):.1f},{y(0):.1f}"/>')
        parts.append(f'<polyline class="{cls}" points="{pts}"/>')
        end = days[-1][series]
        parts.append(f'<text class="end {cls}" x="{x(len(days) - 1) + 8:.1f}" y="{y(end) + 4:.1f}">{end} {cls}</text>')
    first, last = days[0][0], days[-1][0]
    parts.append(f'<text class="tick" x="{l}" y="{h - 8}">{first.day} {first:%b}</text>'
                 f'<text class="tick" x="{w - r}" y="{h - 8}" text-anchor="end">{last.day} {last:%b}</text>')
    label = (f"Pull requests opened and merged, cumulative by day from {first.day} {first:%B} to {last.day} {last:%B} {last.year}: "
             f"{days[-1][1]} opened, {days[-1][2]} merged.")
    return (f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{label}">'
            + "".join(parts) + "</svg>")


def theme_chart(f):
    """Merged pull requests by theme, largest first."""
    rows = sorted(((t["short"], len(k)) for t, k in f["theme_rows"]), key=lambda r: -r[1])
    w, rh, l, r = 480, 25, 226, 38
    h = rh * len(rows) + 6
    top = max(n for _, n in rows)
    parts = []
    for i, (name, n) in enumerate(rows):
        yy = 3 + i * rh
        bw = (w - l - r) * n / top
        label = name[0].upper() + name[1:]
        parts.append(f'<text class="cat" x="{l - 10}" y="{yy + rh / 2 + 4:.1f}" text-anchor="end">{html.escape(label)}</text>'
                     f'<rect class="bar" x="{l}" y="{yy + 5}" width="{bw:.1f}" height="{rh - 10}"/>'
                     f'<text class="val" x="{l + bw + 6:.1f}" y="{yy + rh / 2 + 4:.1f}">{n}</text>')
    label = "Merged pull requests by theme: " + "; ".join(f"{n} {c}" for n, c in rows) + "."
    return f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(label)}">' + "".join(parts) + "</svg>"


def html_values(f, data):
    labels = data["labels"]
    kinds = f["kinds"]
    a1 = [f'<tr><th scope="row">{html.escape(t["name"])}</th><td class="n">{len(keys)}</td>'
          f'<td class="n">{len(projects(keys))}</td><td>{"".join(link(k, labels) for k in t["examples"])}</td></tr>'
          for t, keys in f["theme_rows"]]
    a1.append(f'<tr class="total"><th scope="row">Total</th><td class="n">{f["merged"]}</td><td class="n">{f["merged_projects"]}</td>'
              f'<td>{kinds["fix"]} fixes, {kinds["feature"]} features or new checks, {kinds["test"]} test-only</td></tr>')
    a2 = [f'<tr><th scope="row">Pull requests opened</th><td class="n">{f["opened"]}</td><td>From {f["opened_range_long"]}</td></tr>',
          f'<tr><th scope="row">Merged</th><td class="n">{f["merged"]}</td><td>Across {f["merged_projects"]} projects</td></tr>',
          f'<tr><th scope="row">Closed without merging</th><td class="n">{f["closed"]}</td><td>Across {f["closed_projects"]} projects</td></tr>',
          f'<tr><th scope="row">Still open</th><td class="n">{f["open"]}</td><td>Across {f["open_projects"]} projects '
          '<svg class="tm tm-pending" aria-label="still open" role="img"><use href="#t-pending"/></svg></td></tr>',
          f'<tr><th scope="row">Merged, of those decided</th><td class="n">{f["decided_pct"]}</td><td>{f["merged"]} of {f["decided"]}. '
          'Not a rate over everything opened.</td></tr>',
          f'<tr><th scope="row">Median time to merge</th><td class="n">{f["median_hours"]} h</td><td>{f["within_day"]} of {f["merged"]} '
          f'within a day; slowest {f["slowest_days"]} days</td></tr>']
    b1 = [f'<tr data-stage="{m["stage"]}"><th scope="row">{m["name"]}</th><td>{m["what"]}</td>'
          f'<td>{"".join(link(k, labels) for k in m["merged"])}</td><td>{"".join(link(k, labels) for k in m["open"])}</td></tr>'
          for m in data["judge_modes"]]
    filters = [f'<button type="button" data-stage="all" aria-pressed="true">All<span class="c">{f["modes"]}</span></button>']
    filters += [f'<button type="button" data-stage="{s["id"]}" aria-pressed="false">{s["name"]}<span class="c">'
                f'{sum(m["stage"] == s["id"] for m in data["judge_modes"])}</span></button>' for s in data["stages"]]
    plain = {k: str(v) for k, v in f.items() if isinstance(v, (int, str))}
    return {**plain, "growth_chart": growth_chart(f), "theme_chart": theme_chart(f), "a1_rows": block(a1, " " * 10), "a2_rows": block(a2, " " * 10), "b1_rows": block(b1, " " * 10),
            "b1_filters": block(filters, " " * 6)}


MARKER = re.compile(r"<!--g:(\w+)-->(.*?)<!--/g:\1-->", re.S)


def fill_html(text, values):
    seen = set()

    def put(match):
        name = match.group(1)
        if name not in values:
            sys.exit(f"index.html has a marker for '{name}', which nothing computes")
        seen.add(name)
        return f"<!--g:{name}-->{values[name]}<!--/g:{name}-->"

    out = MARKER.sub(put, text)
    out = replace_one(out, r'(?<=the )\d+ ways AI judges produced wrong scores across \d+ projects',
                      f"{values['modes']} ways AI judges produced wrong scores across {values['judge_projects']} projects", "index.html")
    for required in ("a1_rows", "a2_rows", "b1_rows", "b1_filters", "merged", "asof"):
        if required not in seen:
            sys.exit(f"index.html has no <!--g:{required}--> marker")
    return out


# ---------- llms.txt ----------

def replace_one(text, pattern, new, where):
    found = len(re.findall(pattern, text))
    if found != 1:
        sys.exit(f"{where}: expected one match for {pattern!r}, found {found}")
    return re.sub(pattern, lambda m: new(m) if callable(new) else new, text)


def fill_llms(text, f, data):
    modes = "; ".join(m["short"] for m in data["judge_modes"])
    text = replace_one(text, r"(?m)^(> .*Figures as of ).*?\.$", lambda m: f"{m.group(1)}{f['asof_long']}.", "llms.txt")
    text = replace_one(text, r"(?m)^- \d+ pull requests opened .*$",
                       f"- {f['opened']} pull requests opened {f['opened_range_ascii']}; {f['merged']} merged across "
                       f"{f['merged_projects']} projects; {f['closed']} closed unmerged; {f['open']} open. {f['decided_pct']} of "
                       f"decided PRs merged; median time to merge {f['median_hours']} hours.", "llms.txt")
    text = replace_one(text, r"(?m)^- Themes: .*$",
                       "- Themes: " + ", ".join(f"{t['short']} {len(k)}" for t, k in f["theme_rows"]) + ".", "llms.txt")
    # the heading of part B, and the line under it that names every mode
    text = replace_one(text, r"(?m)^## B\. AI-judge failure modes \(merged fixes in \d+ projects\)\n.*$",
                       f"## B. AI-judge failure modes (merged fixes in {f['judge_projects']} projects)\n"
                       f"{modes[0].upper()}{modes[1:]}.", "llms.txt")
    return text


# ---------- main ----------

def render(record, data):
    """(index.html text, llms.txt text). Raises Hold."""
    f = figures(record, data)
    return fill_html(INDEX.read_text(), html_values(f, data)), fill_llms(LLMS.read_text(), f, data)


def issue_body(missing, titles, data):
    themes = ", ".join(f"`{t['id']}` {t['name']}" for t in data["themes"])
    rows = "\n".join(f"- [{k}](https://github.com/{k.replace('#', '/pull/')}) {titles.get(k, '')}".rstrip() for k in missing)
    return (f"These merged pull requests have no theme yet, so the record on the page is held at its last figures.\n\n{rows}\n\n"
            f"Add each to `prs` in `data/contributions.json` with a `theme` and a `kind` ({', '.join(data['kinds'])}). "
            f"If it fixes an AI-judge failure, also add it to that mode's `merged` list. The next run publishes.\n\n"
            f"Themes: {themes}\n")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["render", "update"])
    parser.add_argument("--issue-body", type=Path)
    args = parser.parse_args(argv)
    data = json.loads(DATA.read_text())
    old = json.loads(RECORD.read_text())
    record, titles = old, {}
    if args.command == "update":
        record, titles = to_record(fetch())
        check_against(old, record)
    try:
        index, llms = render(record, data)
    except Hold as hold:
        print(hold, *hold.missing, sep="\n", file=sys.stderr)
        if args.issue_body:
            args.issue_body.write_text(issue_body(hold.missing, titles, data))
        return HOLD
    INDEX.write_text(index)
    LLMS.write_text(llms)
    RECORD.write_text(dump_record(record))
    print(f"{len(record['merged'])} merged, {len(record['open'])} open, {len(record['closed'])} closed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
