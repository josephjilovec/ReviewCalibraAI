"""Deterministic synthetic reviewer-matching benchmark, no personal data."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from statistics import mean
from time import perf_counter

from .matcher import assign_reviewers


SCENARIOS = {
    "balanced": (60, 40, 4, 0.05),
    "capacity-limited": (24, 60, 3, 0.05),
    "conflict-heavy": (100, 80, 4, 0.30),
}


def synthetic_data(scenario: str, seed: int = 20270101):
    """Generate fictional topic labels, author identifiers, and reviewer loads."""
    reviewer_count, paper_count, max_load, conflict_rate = SCENARIOS[scenario]
    rng = random.Random(seed)
    topics = [f"topic-{i}" for i in range(12)]
    submissions = {
        f"p{i:03d}": {
            "id": f"p{i:03d}", "title": f"Synthetic paper {i}",
            "keywords": rng.sample(topics, 3),
            "author_emails": [f"paper{i}@example.invalid"],
        }
        for i in range(paper_count)
    }
    reviewers = {}
    for i in range(reviewer_count):
        rid = f"r{i:03d}"
        reviewers[rid] = {
            "id": rid, "name": f"Synthetic reviewer {i}",
            "expertise": rng.sample(topics, 4),
            "max_load": max_load, "current_load": rng.randrange(0, max_load),
            "conflicts": [f"paper{j}@example.invalid" for j in range(paper_count)
                          if rng.random() < conflict_rate],
        }
    return reviewers, submissions


def normalized(values):
    return {v.strip().casefold() for v in values}


def check_assignment(reviewers, submissions, assignments, count, threshold):
    """Independent hard-constraint verifier; not an optimality proof."""
    if set(assignments) != set(submissions):
        raise ValueError("Assignments omit or add paper IDs")
    loads = {rid: r["current_load"] for rid, r in reviewers.items()}
    assigned = 0
    fully_covered = 0
    scores = []
    for pid, entry in assignments.items():
        paper = submissions[pid]
        rows = entry["assigned"]
        ids = [row["reviewer_id"] for row in rows]
        if len(ids) != entry["num_assigned"] or len(ids) > count or len(ids) != len(set(ids)):
            raise ValueError(f"{pid}: invalid review count or duplicate reviewer")
        fully_covered += len(ids) == count
        for row in rows:
            rid = row["reviewer_id"]
            if rid not in reviewers:
                raise ValueError("Unknown reviewer ID")
            reviewer = reviewers[rid]
            conflicts = normalized(reviewer.get("conflicts", []))
            if reviewer.get("email"):
                conflicts.add(reviewer["email"].strip().casefold())
            if conflicts & normalized(paper["author_emails"]):
                raise ValueError(f"{pid}: declared conflict")
            expertise, keywords = normalized(reviewer["expertise"]), normalized(paper["keywords"])
            union = expertise | keywords
            expected = len(expertise & keywords) / len(union) if union else 0.0
            if row["score"] != expected or expected < threshold:
                raise ValueError(f"{pid}: invalid affinity")
            loads[rid] += 1
            scores.append(expected)
        assigned += len(ids)
    if any(loads[rid] > reviewer["max_load"] for rid, reviewer in reviewers.items()):
        raise ValueError("Reviewer capacity exceeded")
    requested = count * len(submissions)
    capacity = sum(r["max_load"] - r["current_load"] for r in reviewers.values())
    signature = hashlib.sha256(json.dumps(assignments, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest()
    return {
        "requested_slots": requested, "available_capacity": capacity,
        "assigned_slots": assigned, "missing_slots": requested - assigned,
        "fully_covered_papers": fully_covered,
        "mean_affinity": round(mean(scores), 6) if scores else None,
        "maximum_final_load": max(loads.values(), default=0),
        "assignment_sha256": signature,
    }


def run_benchmark(seed=20270101, *, timing=False):
    results = {}
    for scenario in SCENARIOS:
        reviewers, submissions = synthetic_data(scenario, seed)
        start = perf_counter()
        assignments = assign_reviewers(reviewers, submissions, reviews_per_paper=3,
                                       min_affinity=0.15)
        elapsed = perf_counter() - start
        report = check_assignment(reviewers, submissions, assignments, 3, 0.15)
        report.update({"reviewers": len(reviewers), "papers": len(submissions)})
        if timing:
            report["assignment_seconds"] = round(elapsed, 6)
        results[scenario] = report
    return {
        "seed": seed, "synthetic_only": True, "reviews_per_paper": 3,
        "min_affinity": 0.15, "hard_constraint_validation": "passed",
        "scenarios": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20270101)
    parser.add_argument("--timing", action="store_true", help="Include host-dependent wall time")
    args = parser.parse_args()
    print(json.dumps(run_benchmark(args.seed, timing=args.timing), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
