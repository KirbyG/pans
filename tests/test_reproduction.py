"""Extent-level reproduction against published redescriptions.

Each published redescription reports a contingency table over the entities.
Re-deriving those integers from our own evaluation checks the extent machinery
without running any search, so a disagreement localizes to parsing, column
alignment, tie handling or missing values rather than to the algorithm.

The benchmark data is not in the repository. Point `PANS_BENCHMARK_DIR` at a
checkout of github.com/zliobaite/teeth-redescription to run these; without it
they skip.
"""

import csv
import os
from pathlib import Path

import numpy as np
import pytest

from pans.clired_query import evaluate

TRAITS = "IUCN_all-splits_nbspc3+_agg_rounded3.csv"
BIO = "IUCN_all_nbspc3+_bio.csv"
PUBLISHED = "biotraits_i.01o.6_rounded3.queries"

# Coordinates are carried in the view but are not mineable variables, so they
# take no position in the vN numbering.
NOT_MINEABLE = {"ID", "longitude", "latitude"}


def benchmark_dir() -> Path:
    location = os.environ.get("PANS_BENCHMARK_DIR")
    if not location:
        pytest.skip("set PANS_BENCHMARK_DIR to run reproduction tests")
    path = Path(location)
    if not (path / PUBLISHED).exists():
        pytest.skip(f"{PUBLISHED} not found under {path}")
    return path


def load_view(path: Path) -> list[np.ndarray]:
    """Mineable columns of a view, in the order queries index them."""
    rows = list(csv.reader(path.open()))
    header, mask, data = rows[0], rows[1], rows[2:]
    # The mask omits the leading identifier column.
    flags = ["T"] + mask[1:]
    keep = [
        i
        for i, (name, flag) in enumerate(zip(header, flags, strict=True))
        if flag == "T" and name not in NOT_MINEABLE
    ]
    table = np.array([[row[i] for i in keep] for row in data], dtype=np.float64)
    return [table[:, j] for j in range(table.shape[1])]


@pytest.fixture(scope="module")
def published():
    directory = benchmark_dir()
    left = load_view(directory / TRAITS)
    right = load_view(directory / BIO)
    with (directory / PUBLISHED).open() as handle:
        records = list(csv.DictReader(handle, delimiter="\t"))
    return left, right, records


def test_views_have_the_variable_counts_the_queries_index(published):
    left, right, _ = published
    assert len(left) == 11
    assert len(right) == 19


def test_every_published_redescription_reproduces_its_contingency_table(published):
    left, right, records = published
    assert len(records) == 384

    mismatches = []
    for record in records:
        in_left = evaluate(record["query_LHS"], left)
        in_right = evaluate(record["query_RHS"], right)
        computed = (
            int((in_left & ~in_right).sum()),
            int((in_right & ~in_left).sum()),
            int((in_left & in_right).sum()),
        )
        reported = (
            int(record["card_alpha"]),
            int(record["card_beta"]),
            int(record["card_gamma"]),
        )
        if computed != reported:
            mismatches.append((record["query_LHS"], record["query_RHS"], computed, reported))

    assert not mismatches, f"{len(mismatches)}/{len(records)} disagree; first: {mismatches[0]}"


def test_reported_accuracy_is_jaccard_of_the_two_extents(published):
    left, right, records = published
    for record in records:
        in_left = evaluate(record["query_LHS"], left)
        in_right = evaluate(record["query_RHS"], right)
        union = int((in_left | in_right).sum())
        jaccard = int((in_left & in_right).sum()) / union
        assert jaccard == pytest.approx(float(record["acc"]), abs=1e-6)
