"""Validate inputs, calculate true affinities, and assign reviewers."""
from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import pandas as pd


def _strings(value, field, item_id):
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise ValueError(f"{item_id}: {field} must be an array of nonempty strings")
    return {x.strip().casefold() for x in value}


def _validate(items, kind):
    if not isinstance(items, dict):
        raise ValueError(f"{kind} must be a dictionary indexed by ID")
    for key, row in items.items():
        if not isinstance(row, dict) or not isinstance(key, str) or not key.strip() or row.get("id", key) != key:
            raise ValueError(f"{kind}: invalid ID or record")
        label = "name" if kind == "reviewers" else "title"
        if not isinstance(row.get(label), str) or not row[label].strip():
            raise ValueError(f"{key}: {label} must be nonempty text")
        if kind == "reviewers":
            _strings(row.get("expertise"), "expertise", key)
            _strings(row.get("conflicts", []), "conflicts", key)
            for field in ("current_load", "max_load"):
                if type(row.get(field)) is not int or row[field] < 0:
                    raise ValueError(f"{key}: {field} must be a nonnegative integer")
            if row["current_load"] > row["max_load"]:
                raise ValueError(f"{key}: current_load exceeds max_load")
            if "email" in row and (not isinstance(row["email"], str) or not row["email"].strip()):
                raise ValueError(f"{key}: email must be nonempty text")
        else:
            _strings(row.get("keywords"), "keywords", key)
            _strings(row.get("author_emails"), "author_emails", key)


def _load(path, kind):
    with Path(path).open(encoding="utf-8") as source:
        rows = json.load(source)
    if not isinstance(rows, list):
        raise ValueError(f"{kind} file must contain a JSON array")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError(f"{kind}: each record requires a nonempty string id")
        if row["id"] in result:
            raise ValueError(f"{kind}: duplicate ID {row['id']}")
        result[row["id"]] = row
    _validate(result, kind)
    return result


def load_data(reviewers_path, submissions_path):
    return _load(reviewers_path, "reviewers"), _load(submissions_path, "submissions")


def compute_affinity_scores(reviewers, submissions):
    """Jaccard keyword overlap; negative infinity marks explicit conflicts."""
    _validate(reviewers, "reviewers")
    _validate(submissions, "submissions")
    paper_terms = {pid: _strings(p["keywords"], "keywords", pid) for pid, p in submissions.items()}
    authors = {pid: _strings(p["author_emails"], "author_emails", pid) for pid, p in submissions.items()}
    rows = []
    for rid, reviewer in reviewers.items():
        terms = _strings(reviewer["expertise"], "expertise", rid)
        conflicts = _strings(reviewer.get("conflicts", []), "conflicts", rid)
        if reviewer.get("email"):
            conflicts.add(reviewer["email"].strip().casefold())
        scores = []
        for pid in submissions:
            if conflicts & authors[pid]:
                scores.append(float("-inf"))
                continue
            union = terms | paper_terms[pid]
            scores.append(len(terms & paper_terms[pid]) / len(union) if union else 0.0)
        rows.append(scores)
    return pd.DataFrame(rows, index=list(reviewers), columns=list(submissions), dtype=float)


def assign_reviewers(reviewers, submissions, reviews_per_paper=3, min_affinity=0.0):
    """Maximize filled eligible slots using augmenting paths, with ranked choices.

    Capacity, explicit conflicts, and one reviewer per paper are hard constraints.
    Affinity and current utilization rank candidate edges, but are not a global
    optimum for total affinity or fairness.
    """
    if type(reviews_per_paper) is not int or reviews_per_paper < 1:
        raise ValueError("reviews_per_paper must be a positive integer")
    if not 0 <= min_affinity <= 1:
        raise ValueError("min_affinity must be between 0 and 1")
    affinity = compute_affinity_scores(reviewers, submissions)
    available = {rid: r["max_load"] - r["current_load"] for rid, r in reviewers.items()}
    score_rows = affinity.to_dict()
    eligible = {
        pid: [rid for rid in reviewers if available[rid] > 0 and score_rows[pid][rid] >= min_affinity]
        for pid in submissions
    }
    assigned = {pid: set() for pid in submissions}
    work = {rid: set() for rid in reviewers}

    def ranked(pid):
        return sorted(eligible[pid], key=lambda rid: (
            -score_rows[pid][rid],
            (reviewers[rid]["current_load"] + len(work[rid])) / reviewers[rid]["max_load"],
            rid))

    def augment(start):
        # Search alternating paper -> reviewer -> currently assigned paper
        # edges until we find spare capacity, then flip the path.
        queue = deque([start])
        seen_papers = {start}
        parent_reviewer = {}
        parent_paper = {}
        while queue:
            pid = queue.popleft()
            for rid in ranked(pid):
                if rid in assigned[pid] or rid in parent_reviewer:
                    continue
                parent_reviewer[rid] = pid
                if len(work[rid]) < available[rid]:
                    while True:
                        paper = parent_reviewer[rid]
                        assigned[paper].add(rid)
                        work[rid].add(paper)
                        if paper == start:
                            return True
                        old = parent_paper[paper]
                        assigned[paper].remove(old)
                        work[old].remove(paper)
                        rid = old
                for other in sorted(work[rid]):
                    if other not in seen_papers:
                        seen_papers.add(other)
                        parent_paper[other] = rid
                        queue.append(other)
        return False

    # Fill one slot per paper per pass, with constrained papers first.
    order = sorted(submissions, key=lambda pid: (len(eligible[pid]), pid))
    for _ in range(min(reviews_per_paper, len(reviewers))):
        progress = False
        for pid in order:
            if len(assigned[pid]) < reviews_per_paper:
                progress |= augment(pid)
        if not progress:
            break
    return {
        pid: {
            "assigned": [{"reviewer_id": rid, "score": score_rows[pid][rid]}
                         for rid in sorted(assigned[pid], key=lambda rid: (-score_rows[pid][rid], rid))],
            "num_assigned": len(assigned[pid]),
        } for pid in submissions
    }
