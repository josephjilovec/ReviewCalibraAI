"""Command-line interface with packaged demo and auditable CSV output."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import pstdev
import sys
from .matcher import load_data, assign_reviewers


def summary(reviewers, assignments, requested):
    counts = Counter(r["reviewer_id"] for a in assignments.values() for r in a["assigned"])
    scores = [r["score"] for a in assignments.values() for r in a["assigned"]]
    total_slots = len(assignments) * requested
    return {
        "assigned_reviews": len(scores),
        "requested_reviews": total_slots,
        "missing_reviews": total_slots - len(scores),
        "fully_covered_papers": sum(a["num_assigned"] == requested for a in assignments.values()),
        "paper_count": len(assignments),
        "average_affinity": sum(scores) / len(scores) if scores else None,
        "final_load_stddev": pstdev([r["current_load"] + counts[rid] for rid, r in reviewers.items()]) if reviewers else None,
    }


def write_csv(path, assignments, requested):
    # IDs may be user-supplied; prevent spreadsheet formula injection.
    def safe(value):
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value

    with Path(path).open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["paper_id", "reviewer_id", "affinity", "slot_status"])
        for pid, assignment in assignments.items():
            for review in assignment["assigned"]:
                writer.writerow([safe(pid), safe(review["reviewer_id"]), f"{review['score']:.6f}", "assigned"])
            for _ in range(requested - assignment["num_assigned"]):
                writer.writerow([safe(pid), "", "", "unfilled"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use bundled sample data (default without inputs)")
    parser.add_argument("--reviewers", type=Path, help="reviewer JSON array")
    parser.add_argument("--submissions", type=Path, help="submission JSON array")
    parser.add_argument("--reviews-per-paper", type=int, default=3)
    parser.add_argument("--min-affinity", type=float, default=0.0, help="minimum Jaccard overlap in [0, 1]")
    parser.add_argument("--output", type=Path, help="CSV or JSON file; custom inputs default to assignments.csv")
    args = parser.parse_args(argv)
    if bool(args.reviewers) != bool(args.submissions):
        parser.error("--reviewers and --submissions must be supplied together")
    if args.demo and args.reviewers:
        parser.error("--demo cannot be combined with custom input files")
    demo = args.reviewers is None
    data = Path(__file__).parent / "data"
    output = args.output or (None if demo else Path("assignments.csv"))
    try:
        if output and output.suffix.lower() not in (".csv", ".json"):
            raise ValueError("output must end in .csv or .json")
        if output and not demo and output.resolve() in (args.reviewers.resolve(), args.submissions.resolve()):
            raise ValueError("output must not overwrite an input file")
        reviewers, submissions = load_data(
            data / "sample_reviewers.json" if demo else args.reviewers,
            data / "submissions.json" if demo else args.submissions,
        )
        assignments = assign_reviewers(reviewers, submissions, args.reviews_per_paper, args.min_affinity)
        metrics = summary(reviewers, assignments, args.reviews_per_paper)
        if demo:
            for pid, assignment in assignments.items():
                print(f"{pid}: {submissions[pid]['title']}")
                for review in assignment["assigned"]:
                    print(f"  {reviewers[review['reviewer_id']]['name']} ({review['score']:.3f})")
                if assignment["num_assigned"] < args.reviews_per_paper:
                    print(f"  WARNING: {args.reviews_per_paper-assignment['num_assigned']} unfilled slot(s)")
        if output:
            if output.suffix.lower() == ".json":
                output.write_text(json.dumps({"summary": metrics, "assignments": assignments},
                                             ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            else:
                write_csv(output, assignments, args.reviews_per_paper)
            print(f"Assignments written to {output}")
        print(json.dumps(metrics, indent=2))
        if metrics["missing_reviews"]:
            print("WARNING: not all requested review slots could be filled.", file=sys.stderr)
            return 1
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
