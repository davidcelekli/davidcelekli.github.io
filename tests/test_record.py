"""python3 -m unittest discover tests"""
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FROZEN = Path(__file__).resolve().parent / "fixtures" / "2026-12-22"  # the pages and data as published on 22 Dec 2026
sys.path.insert(0, str(ROOT / "tools"))
import record  # noqa: E402


class Sandbox(unittest.TestCase):
    """Each test works on copies of the frozen 22 Dec pages and data, never the live files, which move every hour."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "data").mkdir()
        for name in ("index.html", "llms.txt", "data/record.json", "data/contributions.json"):
            shutil.copy(FROZEN / Path(name).name, self.dir / name)
        self.saved = {k: getattr(record, k) for k in ("INDEX", "LLMS", "RECORD", "DATA", "rest")}
        record.INDEX, record.LLMS = self.dir / "index.html", self.dir / "llms.txt"
        record.RECORD, record.DATA = self.dir / "data/record.json", self.dir / "data/contributions.json"

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(record, k, v)
        shutil.rmtree(self.dir)

    def read(self, name):
        return (self.dir / name).read_text()

    def data(self):
        return json.loads(self.read("data/contributions.json"))

    def rec(self):
        return json.loads(self.read("data/record.json"))


def search_from(rec, titles=None, drop_last_page=False):
    """A stand-in for GitHub's REST search that serves a record in pages of 100, as the API does."""
    by_state = {"is:merged": rec["merged"], "is:open": rec["open"], "is:closed is:unmerged": rec["closed"]}

    def rest(path):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        q, page = query["q"][0], int(query["page"][0])
        rows = by_state[next(s for s in sorted(by_state, key=len, reverse=True) if q.endswith(s))]
        chunk = rows[(page - 1) * 100:page * 100]
        if drop_last_page and page * 100 >= len(rows):
            chunk = chunk[:-1]
        items = []
        for r in chunk:
            repo, number = r["pr"].split("#")
            items.append({"number": int(number), "title": (titles or {}).get(r["pr"], "a title"), "created_at": r["created"],
                          "closed_at": r.get("closed") or r.get("merged"), "pull_request": {"merged_at": r.get("merged")},
                          "html_url": f"https://github.com/{repo}/pull/{number}"})
        return {"total_count": len(rows), "incomplete_results": False, "items": items}
    return rest


class TodaysPages(Sandbox):
    def test_render_reproduces_the_published_pages(self):
        """The figures typed by hand on 22 Dec are exactly what the record and data give: a quiet run has no diff."""
        before = {n: self.read(n) for n in ("index.html", "llms.txt", "data/record.json")}
        self.assertEqual(record.main(["render"]), 0)
        for name, text in before.items():
            self.assertEqual(self.read(name), text, name)

    def test_the_figures_of_22_december(self):
        f = record.figures(self.rec(), self.data())
        self.assertEqual((f["opened"], f["merged"], f["merged_projects"], f["closed"], f["closed_projects"], f["open"],
                          f["open_projects"]), (340, 123, 49, 12, 11, 205, 123))
        self.assertEqual((f["decided_pct"], f["median_hours"], f["within_day"], f["slowest_days"]), ("91%", "17.0", 70, "11.5"))
        self.assertEqual((f["asof"], f["opened_range"], f["single_merge_projects"]), ("22 Dec 2026", "10–22 Dec 2026", 19))
        self.assertEqual(f["kinds"], {"fix": 80, "feature": 28, "test": 15})
        self.assertEqual([(len(k), len(record.projects(k))) for _, k in f["theme_rows"]],
                         [(24, 12), (15, 8), (6, 5), (19, 13), (10, 8), (21, 12), (9, 4), (7, 3), (4, 4), (8, 5)])
        self.assertEqual((f["ai_prs"], f["money_prs"], f["modes"], f["judge_projects"]), (45, 50, 14, 16))
        # keyword counts over the descriptions; the hand-typed page said at least 55, 43 and 106 by rules not kept
        self.assertEqual((f["fails_first"], f["hand_checked"], f["ai_disclosed"]), (81, 40, 110))

    def test_markers_hide_nothing_visible(self):
        """With the markers taken out, the page reads as it did when the figures were typed by hand."""
        text = self.read("index.html")
        bare = re.sub(r"<!--/?g:\w+-->", "", text)
        self.assertIn('<span class="f">91% merged</span>', bare)
        self.assertIn("<td>From 10 to 22 December 2026</td>", bare)
        self.assertIn("80 fixes, 28 features or new checks, 15 test-only", bare)
        self.assertNotIn("<!--g:", self.read("llms.txt"))


class NewMerge(Sandbox):
    def add_merge(self, key="example-org/example#7", merged="2026-12-23T15:00:00Z"):
        rec = self.rec()
        rec["merged"].append({"pr": key, "created": "2026-12-23T12:00:00Z", "merged": merged})
        return rec

    def test_a_merge_with_no_theme_holds_the_page_and_writes_an_issue(self):
        rec = self.add_merge()
        record.rest = search_from(rec, {"example-org/example#7": "Fix the totals"})
        before = {n: self.read(n) for n in ("index.html", "llms.txt", "data/record.json")}
        body = self.dir / "issue.md"
        self.assertEqual(record.main(["update", "--issue-body", str(body)]), record.HOLD)
        for name, text in before.items():
            self.assertEqual(self.read(name), text, f"{name} was written while held")
        issue = body.read_text()
        self.assertIn("[example-org/example#7](https://github.com/example-org/example/pull/7) Fix the totals", issue)
        self.assertIn("`theme`", issue)

    def test_a_classified_merge_updates_every_figure(self):
        rec = self.add_merge()
        data = self.data()
        data["prs"]["example-org/example#7"] = {"theme": "M", "kind": "fix"}
        (self.dir / "data/contributions.json").write_text(json.dumps(data))
        record.rest = search_from(rec)
        self.assertEqual(record.main(["update"]), 0)
        page, llms = self.read("index.html"), self.read("llms.txt")
        self.assertIn('<td class="n">124</td><td>Across 50 projects</td>', page)
        self.assertIn('<tr><th scope="row">Money arithmetic</th><td class="n">20</td><td class="n">14</td>', page)
        self.assertIn("81 fixes, 28 features or new checks, 15 test-only", page)
        self.assertIn("<!--g:opened-->341<!--/g:opened--> PRs opened, <!--g:opened_range-->10–23 Dec 2026", page)
        self.assertIn("Figures as of <!--g:asof-->23 Dec 2026", page)
        self.assertIn("- 341 pull requests opened 10-23 Dec 2026; 124 merged across 50 projects;", llms)
        self.assertIn("money arithmetic 20,", llms)
        self.assertIn("Figures as of 23 December 2026.", llms)
        self.assertIn("example-org/example#7", [r["pr"] for r in self.rec()["merged"]])
        # and a second run with nothing new changes nothing
        before = {n: self.read(n) for n in ("index.html", "llms.txt", "data/record.json")}
        self.assertEqual(record.main(["update"]), 0)
        self.assertEqual(before, {n: self.read(n) for n in before})


class Doubts(Sandbox):
    def test_a_short_read_from_search_writes_nothing(self):
        record.rest = search_from(self.rec(), drop_last_page=True)
        with self.assertRaises(SystemExit):
            record.main(["update"])

    def test_a_merge_vanishing_from_search_writes_nothing(self):
        rec = copy.deepcopy(self.rec())
        rec["merged"] = rec["merged"][1:]
        record.rest = search_from(rec)
        before = self.read("index.html")
        with self.assertRaises(SystemExit) as stop:
            record.main(["update"])
        self.assertIn("missing from search", str(stop.exception))
        self.assertEqual(self.read("index.html"), before)

    def test_a_judge_mode_citing_an_unmerged_pr_is_refused(self):
        data = self.data()
        data["judge_modes"][0]["merged"].append("Giskard-AI/giskard-oss#3052")
        with self.assertRaises(SystemExit):
            record.figures(self.rec(), data)

    def test_an_unknown_marker_is_refused(self):
        page = self.read("index.html").replace("<!--g:modes-->14<!--/g:modes--> modes", "<!--g:nonsense-->14<!--/g:nonsense--> modes")
        (self.dir / "index.html").write_text(page)
        with self.assertRaises(SystemExit):
            record.main(["render"])


@unittest.skipIf(os.environ.get("GITHUB_ACTIONS"), "the workflow checks the live tree by running it")
class LiveTree(unittest.TestCase):
    def test_the_committed_pages_match_their_data(self):
        """Locally: index.html and llms.txt as committed are what render would write, so nobody hand-edited a figure."""
        index, llms = record.render(json.loads(record.RECORD.read_text()), json.loads(record.DATA.read_text()))
        self.assertEqual(index, record.INDEX.read_text())
        self.assertEqual(llms, record.LLMS.read_text())


class DescriptionChecks(unittest.TestCase):
    def test_a_test_failing_on_the_old_code(self):
        yes = ["- On master 8 of these 10 new cases fail.", "Before the fix: 13 of the new tests failed.",
               "Com o código antigo: `9 failed | 41 passed (50)`", "12 of them fail without the fix."]
        no = ["19 tests fail on this Mac because scipy is not installed; the same tests fail on `main`.",
              "On `main` it prints 50%, which counts Maybe as a fail.", "All tests pass."]
        for body in yes:
            self.assertIn("fails_first", record.checks(body), body)
        for body in no:
            self.assertNotIn("fails_first", record.checks(body), body)

    def test_values_worked_out_by_hand(self):
        self.assertIn("hand_checked", record.checks("Every expected figure is worked out by hand."))
        self.assertIn("hand_checked", record.checks("Os valores esperados foram calculados à mão."))
        self.assertNotIn("hand_checked", record.checks("The React UI was not checked by hand."))
        self.assertNotIn("hand_checked", record.checks("Objects built by hand count as readable."))

    def test_ai_disclosure(self):
        self.assertIn("ai_disclosed", record.checks("AI-assisted: prepared with Claude Code."))
        self.assertEqual(record.checks(None), [])


class Dates(unittest.TestCase):
    def test_ranges(self):
        r = record.date_range
        self.assertEqual(r(date(2026, 12, 10), date(2026, 12, 22), "–", "short"), "10–22 Dec 2026")
        self.assertEqual(r(date(2026, 12, 10), date(2026, 12, 22), "to", "long"), "10 to 22 December 2026")
        self.assertEqual(r(date(2026, 12, 10), date(2027, 1, 3), "–", "short"), "10 Dec 2026 – 3 Jan 2027")
        self.assertEqual(r(date(2027, 1, 10), date(2027, 2, 3), "to", "long"), "10 January to 3 February 2027")

    def test_new_york_dates(self):
        """A PR opened at 00:56 UTC on the 23rd was opened on the 22nd in New York."""
        self.assertEqual(record.day(record.when("2026-12-23T00:56:43Z")), date(2026, 12, 22))


if __name__ == "__main__":
    unittest.main()
