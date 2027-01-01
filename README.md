# ReviewCalibraAI

A lightweight, auditable reviewer-to-paper assignment tool for conference chairs. It ranks eligible reviewers by keyword overlap and workload, respects declared conflicts and maximum reviewer loads, and uses an augmenting-path assignment algorithm to fill as many eligible review slots as possible. It reports incomplete assignments rather than hiding them.

This is a deterministic keyword-based decision-support tool, not a machine-learning model. It does not infer conflicts, seniority, demographic fairness or reviewer quality and should not replace human conflict checks.

## Quick start

Install [Python 3.10+](https://www.python.org/downloads/) and optionally [Git](https://git-scm.com/downloads/). Clone the repo, or download **Code → Download ZIP** from GitHub and unzip it.

```sh
git clone https://github.com/josephjilovec/ReviewCalibraAI.git
cd ReviewCalibraAI
python -m venv .venv
```

Activate the environment:

| Windows PowerShell | macOS / Linux |
| --- | --- |
| `.\.venv\Scripts\Activate.ps1` | `source .venv/bin/activate` |

On Windows, if activation is blocked, use `.\.venv\Scripts\python.exe` in place of `python`. On macOS/Linux, if `python` isn't available before activation, use `python3` to create the environment.

```sh
python -m pip install .
reviewcalibraai --demo
```

Alternatively, run `python -m reviewcalibraai --demo`, or from a source checkout install `python -m pip install -r requirements.txt` and run `python scripts/main.py --demo`. The project can be installed directly from the GitHub checkout; no PyPI release is required.

The included six-paper, six-reviewer synthetic dataset should yield 18 assigned reviews and 6 fully covered papers at the default settings. No account, API key or Internet connection is needed after Python dependencies are installed. Demo data comes bundled with the installed package.

## Match your own data

Create two UTF-8 JSON files. Both must contain arrays of objects with unique string IDs. See [sample reviewers](data/sample_reviewers.json) and [sample submissions](data/submissions.json).

`reviewers.json`:

```json
[
  {
    "id": "r1",
    "name": "Reviewer One",
    "expertise": ["machine learning", "vision"],
    "max_load": 5,
    "current_load": 1,
    "email": "reviewer@example.org",
    "conflicts": ["coauthor@example.org"]
  }
]
```

`submissions.json`:

```json
[
  {
    "id": "p1",
    "title": "Image Classification",
    "keywords": ["machine learning", "vision"],
    "author_emails": ["author@example.org"]
  }
]
```

Reviewer `max_load` and `current_load` are nonnegative integers, with current load no greater than maximum. The optional `email` automatically blocks self-review, and `conflicts` lists any other author emails that must not be assigned to this reviewer. Supply all known conflicts; missing conflicts are not inferred. The example uses one reviewer and one paper, so request one review.

```sh
reviewcalibraai --reviewers reviewers.json --submissions submissions.json --reviews-per-paper 1 --min-affinity 0.1 --output assignments.csv
```

For a conference that normally wants three reviewers per paper, omit `--reviews-per-paper` or set it to 3. A `--min-affinity` of 0 permits zero-keyword-overlap assignments to maximize eligible coverage. Raising it makes the expertise filter stricter and may leave review slots unfilled.

## Output

- CSV (default for custom data): one row per review slot, with paper ID, reviewer ID, original affinity and assigned/unfilled status. This can be filtered and audited in a spreadsheet.
- JSON: choose `--output assignments.json` to save structured assignments with aggregate metrics.
- CLI summary: requested, assigned and missing slots, number of fully covered papers, mean raw affinity, and population standard deviation of final loads (including reviewers with zero new assignments).

An exit code of 0 means all requested slots were filled, 1 means the tool ran successfully but coverage is incomplete, and 2 means invalid input or a local error. Incomplete assignments are still written for inspection. Keep reviewer/author data and output private; the application runs locally and makes no external API calls.

## How matching works

1. Normalize keywords and email addresses by trimming whitespace and ignoring case.
2. Compute Jaccard similarity (intersection divided by union) for each reviewer/paper pair. Declared author-email conflicts and reviewer self-review are excluded.
3. Rank eligible candidates by affinity, then current utilization, then reviewer ID for reproducibility. Fill review slots with constrained papers considered first.
4. Search alternating reassignment paths when a reviewer is at capacity, preserving each paper's existing review count while increasing total filled slots where feasible.
5. Return true, unpenalized affinity scores and report any missing slots.

The algorithm maximizes the number of filled slots subject to these hard constraints (capacity, conflict, minimum affinity, unique reviewer per paper). It does not solve a global optimization of total expertise or fairness. Workload is a ranking tie-breaker. Input quality and human review remain essential. The score matrix scales with reviewer count × paper count; very large conferences should benchmark with representative data.

## Development and tests

From the repo root, using the activated environment:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m pip install .
python -m reviewcalibraai --demo
```

The suite checks the demo, exact affinity, declared conflicts, self-review, capacity, incomplete/empty input, reassignment, brute-force comparisons on small random matching graphs, validation and CLI/CSV/JSON output. The code resides in `reviewcalibraai/`; `scripts/main.py` and `utils/helper.py` are source-checkout compatibility entry points. Packaged demo data is in `reviewcalibraai/data/`.

## License

MIT.

### Reproducible synthetic assignment benchmark

Run the installed package or a local source checkout:

```sh
python -m reviewcalibraai.benchmark
python -m reviewcalibraai.benchmark --seed 20270101 --timing
```

The default command emits a deterministic JSON report with a SHA-256 fingerprint
of the sorted assignment results. It uses fictional topic labels and
`example.invalid` identifiers; no reviewer or author records are needed.
The optional timing field is host-dependent and is omitted by default.

Seed 20270101, three requested reviewers/paper and minimum affinity 0.15:

| Synthetic scenario | Reviewers | Papers | Available capacity | Assigned/requested | Missing |
|---|---:|---:|---:|---:|---:|
| Balanced | 60 | 40 | 146 | 120/120 | 0 |
| Capacity-limited | 24 | 60 | 57 | 57/180 | 123 |
| Conflict-heavy | 100 | 80 | 250 | 240/240 | 0 |

The benchmark independently checks declared conflicts, maximum loads, unique
reviewers per paper, exact keyword affinity and requested slots. It reports
coverage, missing slots, mean raw affinity, and highest final load. Separate
seeded small-graph regression tests compare the matcher with an exhaustive
per-paper subset oracle, cover preloaded reviewers and affinity thresholds,
check determinism under reordered input, and test monotonicity under expanded
capacity and stricter affinity.

This benchmark is illustrative, not a claim of production performance, global
affinity/fairness optimality, or success on real conferences. Synthetic inputs
do not establish realistic conflict density, review quality, or institutional
policy compliance. Runtime depends on the machine and dependency versions;
record those when comparing timings. Fingerprints describe the specific run
and are useful for same-version reproducibility, not a cross-version API
guarantee.
