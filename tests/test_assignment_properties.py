"""Seeded independent oracle tests for conflict, capacity, and assignment."""
from copy import deepcopy
from itertools import combinations
import random
import unittest

from reviewcalibraai.benchmark import check_assignment, run_benchmark
from reviewcalibraai.matcher import assign_reviewers


def expected_eligibility(reviewers, papers, threshold):
    # Compute eligible edges independently of the production score matrix.
    def terms(items):
        return {item.strip().casefold() for item in items}

    eligible = {}
    for pid, p in papers.items():
        candidates = []
        for rid, r in reviewers.items():
            if r["current_load"] >= r["max_load"]:
                continue
            conflict = terms(r["conflicts"])
            if "email" in r:
                conflict.add(r["email"].strip().casefold())
            if conflict & terms(p["author_emails"]):
                continue
            keywords = terms(p["keywords"])
            expertise = terms(r["expertise"])
            overlap = sum(term in expertise for term in keywords)
            union_size = len(expertise) + len(keywords) - overlap
            score = overlap / union_size if union_size else 0.0
            if score >= threshold:
                candidates.append(rid)
        eligible[pid] = candidates
    return eligible


def exact_cardinality(reviewers, papers, count, threshold):
    """Exhaustive per-paper subset oracle for small instances."""
    eligible = expected_eligibility(reviewers, papers, threshold)
    order = list(papers)
    available = {rid: r["max_load"] - r["current_load"] for rid, r in reviewers.items()}

    def search(index):
        if index == len(order):
            return 0
        candidates = [rid for rid in eligible[order[index]] if available[rid] > 0]
        best = 0
        for size in range(min(count, len(candidates)) + 1):
            for subset in combinations(candidates, size):
                for rid in subset:
                    available[rid] -= 1
                best = max(best, size + search(index + 1))
                for rid in subset:
                    available[rid] += 1
        return best

    return search(0)


class AssignmentPropertyTests(unittest.TestCase):
    def test_seeded_graphs_match_independent_oracle(self):
        rng = random.Random(4571)
        labels = [" robotics ", "ML", "vision", "ml", "theory"]
        for index in range(160):
            reviewer_count, paper_count = rng.randrange(5), rng.randrange(5)
            count, threshold = rng.randint(1, 3), rng.choice([0, 0.25, 0.5, 1.0])
            papers = {
                f"p{i}": {"title": f"Paper {i}", "keywords": rng.sample(labels, rng.randrange(5)),
                          "author_emails": [f"P{i}@example.invalid "]}
                for i in range(paper_count)
            }
            reviewers = {}
            for i in range(reviewer_count):
                maximum = rng.randint(0, 3)
                r = {"name": f"Reviewer {i}", "expertise": rng.sample(labels, rng.randrange(5)),
                     "max_load": maximum, "current_load": rng.randint(0, maximum),
                     "conflicts": [f"p{j}@example.invalid" for j in range(paper_count)
                                   if rng.random() < 0.25]}
                if paper_count and rng.random() < 0.3:
                    r["email"] = f" p{rng.randrange(paper_count)}@example.invalid"
                reviewers[f"r{i}"] = r

            with self.subTest(case=index, count=count, threshold=threshold):
                before = deepcopy((reviewers, papers))
                result = assign_reviewers(reviewers, papers, count, threshold)
                report = check_assignment(reviewers, papers, result, count, threshold)
                self.assertEqual(report["assigned_slots"],
                                 exact_cardinality(reviewers, papers, count, threshold))
                # Inputs must remain unchanged, and ordering of dictionaries
                # must not change the actual assignment.
                self.assertEqual((reviewers, papers), before)
                reversed_result = assign_reviewers(dict(reversed(list(reviewers.items()))),
                     dict(reversed(list(papers.items()))), count, threshold)
                self.assertEqual(result, reversed_result)

                # Higher capacity cannot reduce maximum cardinality; stricter
                # affinity cannot increase it. Do not require same assignment.
                expanded = {rid: dict(r, max_load=r["max_load"] + 1)
                            for rid, r in reviewers.items()}
                larger = assign_reviewers(expanded, papers, count, threshold)
                strict = assign_reviewers(reviewers, papers, count, 1.0)
                self.assertGreaterEqual(sum(v["num_assigned"] for v in larger.values()),
                                        report["assigned_slots"])
                self.assertLessEqual(sum(v["num_assigned"] for v in strict.values()),
                                     report["assigned_slots"])

    def test_synthetic_benchmark_reproducible_and_honest_shortage(self):
        report = run_benchmark()
        self.assertEqual(report, run_benchmark())
        self.assertEqual(report["hard_constraint_validation"], "passed")
        self.assertEqual(report["scenarios"]["balanced"]["missing_slots"], 0)
        limited = report["scenarios"]["capacity-limited"]
        self.assertGreater(limited["missing_slots"], 0)
        self.assertEqual(limited["requested_slots"],
                         limited["assigned_slots"] + limited["missing_slots"])
        self.assertLessEqual(limited["assigned_slots"], limited["available_capacity"])

    def test_verifier_rejects_conflict_and_overload(self):
        reviewers = {"r": {"name": "R", "expertise": ["x"], "max_load": 1,
                           "current_load": 1, "conflicts": ["a@example.invalid"]}}
        papers = {"p": {"title": "P", "keywords": ["x"],
                        "author_emails": ["a@example.invalid"]}}
        invalid = {"p": {"num_assigned": 1,
                         "assigned": [{"reviewer_id": "r", "score": 1.0}]}}
        with self.assertRaisesRegex(ValueError, "conflict"):
            check_assignment(reviewers, papers, invalid, 1, 0)
        reviewers["r"]["conflicts"] = []
        with self.assertRaisesRegex(ValueError, "capacity"):
            check_assignment(reviewers, papers, invalid, 1, 0)


if __name__ == "__main__":
    unittest.main()
