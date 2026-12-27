import csv
from itertools import product
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from reviewcalibraai.matcher import assign_reviewers, compute_affinity_scores, load_data

ROOT = Path(__file__).resolve().parents[1]


def reviewer(rid, capacity=1, expertise=None, conflicts=None, current=0):
    return {"id": rid, "name": rid, "expertise": expertise or [],
            "max_load": capacity, "current_load": current, "conflicts": conflicts or []}


def paper(pid, keywords=None, authors=None):
    return {"id": pid, "title": pid, "keywords": keywords or [], "author_emails": authors or []}


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.reviewers, self.submissions = load_data(ROOT / "data/sample_reviewers.json",
                                                      ROOT / "data/submissions.json")

    def verify(self, reviewers, submissions, assignments, count, threshold=0):
        scores = compute_affinity_scores(reviewers, submissions)
        loads = {rid: r["current_load"] for rid, r in reviewers.items()}
        for pid, assignment in assignments.items():
            selected = assignment["assigned"]
            self.assertLessEqual(len(selected), count)
            self.assertEqual(assignment["num_assigned"], len(selected))
            self.assertEqual(len({r["reviewer_id"] for r in selected}), len(selected))
            for sel in selected:
                rid = sel["reviewer_id"]
                self.assertGreaterEqual(sel["score"], threshold)
                self.assertEqual(sel["score"], scores.loc[rid, pid])
                loads[rid] += 1
        for rid in loads:
            self.assertLessEqual(loads[rid], reviewers[rid]["max_load"])

    def test_sample(self):
        self.assertEqual(len(self.reviewers), 6)
        self.assertEqual(len(self.submissions), 6)
        self.assertEqual(self.reviewers["r1"]["name"], "Dr. Ada Lovelace")
        scores = compute_affinity_scores(self.reviewers, self.submissions)
        self.assertAlmostEqual(scores.loc["r1", "p01"], 0.6)
        self.assertEqual(scores.loc["r1", "p04"], -float("inf"))
        result = assign_reviewers(self.reviewers, self.submissions)
        self.assertTrue(all(a["num_assigned"] == 3 for a in result.values()))
        self.verify(self.reviewers, self.submissions, result, 3)
        self.assertEqual(result, assign_reviewers(self.reviewers, self.submissions))

    def test_case_insensitive_conflicts_and_self_review(self):
        reviewers = {"a": reviewer("a", 3, [" NLP "], [" AUTHOR@EXAMPLE.COM "]),
                     "b": dict(reviewer("b", 3, ["nlp"]), email="author@example.com"),
                     "c": reviewer("c", 3, ["NLP"])}
        submissions = {"p": paper("p", ["nlp"], ["author@example.com"])}
        result = assign_reviewers(reviewers, submissions)
        self.assertEqual(result["p"]["assigned"], [{"reviewer_id": "c", "score": 1.0}])

    def test_preloaded_capacity_and_threshold(self):
        reviewers = {"full": reviewer("full", 1, ["topic"], current=1),
                     "zero": reviewer("zero", 2, ["unrelated"]),
                     "good": reviewer("good", 2, ["topic"])}
        submissions = {"p": paper("p", ["topic"])}
        result = assign_reviewers(reviewers, submissions, 3, 0.2)
        self.assertEqual(result["p"]["assigned"], [{"reviewer_id": "good", "score": 1.0}])

    def test_empty_and_all_conflicted(self):
        p = {"p": paper("p", authors=["a@x"])}
        self.assertEqual(assign_reviewers({}, p)["p"]["num_assigned"], 0)
        self.assertEqual(assign_reviewers({"r": reviewer("r")}, {}), {})
        self.assertEqual(assign_reviewers({"r": reviewer("r", conflicts=["a@x"])}, p)["p"]["num_assigned"], 0)

    def test_augmenting_path_for_tight_capacity(self):
        # p1 can use a or b; p2 can use a or c; p3 can use a or c.
        # All papers have two eligible reviewers, and initial high-affinity picks
        # can require moving an earlier choice to fill the last slot.
        reviewers = {
            "a": reviewer("a", 1, ["topic"]),
            "b": reviewer("b", 1, ["other"], ["p2@x", "p3@x"]),
            "c": reviewer("c", 1, ["other"], ["p1@x"]),
        }
        submissions = {f"p{i}": paper(f"p{i}", ["topic"], [f"p{i}@x"]) for i in range(1,4)}
        result = assign_reviewers(reviewers, submissions, 1)
        self.assertEqual(sum(a["num_assigned"] for a in result.values()), 3)
        self.verify(reviewers, submissions, result, 1)

    def test_random_small_graphs_match_brute_force_cardinality(self):
        rng = random.Random(123)
        for _ in range(40):
            reviewers = {
                f"r{i}": reviewer(f"r{i}", rng.randint(0,3), [str(i)], [
                    f"p{j}@x" for j in range(3) if rng.random() < 0.35])
                for i in range(3)
            }
            submissions = {f"p{j}": paper(f"p{j}", [str(rng.randrange(3))], [f"p{j}@x"]) for j in range(3)}
            count = rng.randint(1,3)
            result = assign_reviewers(reviewers, submissions, count)
            self.verify(reviewers, submissions, result, count)
            scores = compute_affinity_scores(reviewers, submissions)
            edges = [(pid, rid) for pid in submissions for rid in reviewers if scores.loc[rid, pid] >= 0]
            best = 0
            for bits in product((0,1), repeat=len(edges)):
                selected = [edge for edge, bit in zip(edges, bits) if bit]
                if (all(sum(pid == p for p, _ in selected) <= count for pid in submissions)
                    and all(sum(rid == r for _, r in selected) <= reviewers[rid]["max_load"] for rid in reviewers)):
                    best = max(best, len(selected))
            self.assertEqual(sum(a["num_assigned"] for a in result.values()), best)

    def test_invalid_data(self):
        with self.assertRaises(ValueError):
            assign_reviewers(self.reviewers, self.submissions, 0)
        with self.assertRaises(ValueError):
            assign_reviewers(self.reviewers, self.submissions, min_affinity=1.1)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "reviewers.json"
            p.write_text(json.dumps([reviewer("r"), reviewer("r")]))
            with self.assertRaisesRegex(ValueError, "duplicate ID"):
                load_data(p, ROOT / "data/submissions.json")
            p.write_text(json.dumps([reviewer("r", current=2)]))
            with self.assertRaisesRegex(ValueError, "current_load exceeds"):
                load_data(p, ROOT / "data/submissions.json")

    def test_cli_demo_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args):
                return subprocess.run([sys.executable, str(ROOT / "scripts/main.py"), *args],
                                      cwd=tmp, capture_output=True, text=True)
            demo = run("--demo")
            self.assertEqual(demo.returncode, 0, demo.stderr)
            self.assertIn('"assigned_reviews": 18', demo.stdout)
            self.assertEqual(run("--reviewers", str(ROOT / "data/sample_reviewers.json")).returncode, 2)
            output = Path(tmp) / "out.csv"
            result = run("--reviewers", str(ROOT / "data/sample_reviewers.json"),
                         "--submissions", str(ROOT / "data/submissions.json"), "--output", str(output))
            self.assertEqual(result.returncode, 0, result.stderr)
            with output.open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 18)
            out = Path(tmp) / "out.json"
            result = run("--demo", "--min-affinity", "1", "--output", str(out))
            self.assertEqual(result.returncode, 1)
            self.assertGreater(json.loads(out.read_text())["summary"]["missing_reviews"], 0)


if __name__ == "__main__":
    unittest.main()
