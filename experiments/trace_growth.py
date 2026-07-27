"""Trace one redescription's growth, one extension at a time.

Prints the candidates the search weighed at each step and which it took, so the
gradient can be read directly rather than inferred from summary statistics.

    uv run python experiments/trace_growth.py
"""

import csv
import pathlib

import numpy as np

from pans.ingest import parse_view_header
from pans.mining import MiningParameters
from pans.search import GreedyMiner, best_interval

DATA = pathlib.Path(
    "/private/tmp/claude-501/-Users-kirbygordon-Library-Caches-Google-Chrome"
    "/6359551c-005a-4da6-be0d-c78abf13b31a/scratchpad/benchmark-data/teeth-ecometrics"
)
SKIP = {"id", "longitude", "latitude", "nb_spc"}


def read(path, prefix):
    schema = parse_view_header(path)
    rows = list(csv.reader(path.open()))[schema.header_rows :]
    keep = [
        i
        for i, (name, on) in enumerate(zip(schema.original, schema.enabled, strict=True))
        if on and name.lower() not in SKIP
    ]
    return {
        prefix + schema.names[i]: np.array(
            [
                float(r[i]) if i < len(r) and r[i] not in ("", "?", "NA", "nan") else np.nan
                for r in rows
            ]
        )
        for i in keep
    }


def instrument(column: str) -> str:
    return "tooth" if column.startswith("T:") else "clim"


def main():
    columns = {
        **read(DATA / "IUCN_all-splits_nbspc3+_agg_rounded3.csv", "T:"),
        **read(DATA / "IUCN_all_nbspc3+_bio.csv", "C:"),
    }
    miner = GreedyMiner.from_arrays(columns)
    view = miner._view()
    names = list(columns)
    size = len(next(iter(columns.values())))
    parameters = MiningParameters(max_variables_left=4, max_variables_right=2)
    floor, ceiling = int(0.01 * size), size - int(0.6 * size)

    current = miner._seed("T:MEAN_FCT_AL", "C:bio1_TMeanY", floor, ceiling)
    print(f"seed  J={current.jaccard:.4f}")
    print(f"  left  {current.left.to_sql()}")
    print(f"  right {current.right.to_sql()}\n")

    for step in range(1, 4):
        scored = []
        for side in ("left", "right"):
            used = current.left.columns() if side == "left" else current.right.columns()
            opposite = current.right.columns() if side == "left" else current.left.columns()
            limit = (
                parameters.max_variables_left if side == "left" else parameters.max_variables_right
            )
            if len(used) >= limit:
                continue
            for name in names:
                if name in used or name in opposite:
                    continue
                target = current.right_extent if side == "left" else current.left_extent
                interval = best_interval(miner.columns[name], target)
                if interval is None:
                    continue
                for op in ("AND", "OR"):
                    candidate = miner._apply(current, interval, side, op, view)
                    if miner._admissible(candidate, floor, ceiling):
                        # How much of the column the winning interval spans: a
                        # literal covering nearly everything is a no-op under AND.
                        span = interval.support / size
                        scored.append((candidate.jaccard, name, side, op, span, candidate))

        scored.sort(key=lambda x: -x[0])
        if not scored or scored[0][0] <= current.jaccard:
            print(f"step {step}: nothing improves on {current.jaccard:.4f}")
            break

        print(f"step {step}: best candidates (current J={current.jaccard:.4f})")
        for jaccard, name, side, op, span, _ in scored[:6]:
            delta = jaccard - current.jaccard
            print(
                f"   J={jaccard:.4f} ({delta:+.4f})  {side:5s} {op:3s} "
                f"{name:26s} [{instrument(name)}]  interval spans {span:.0%} of rows"
            )

        _, name, side, op, _, current = scored[0]
        taken = instrument(name)
        grown = current.left if side == "left" else current.right
        facing = current.right if side == "left" else current.left
        print(
            f"   -> took {name} [{taken}] onto {side}; that side is now "
            f"{sorted({instrument(c) for c in grown.columns()})}, "
            f"facing {sorted({instrument(c) for c in facing.columns()})}\n"
        )

    print(f"final J={current.jaccard:.4f}")
    print(f"  left  {sorted(current.left.columns())}")
    print(f"  right {sorted(current.right.columns())}")


if __name__ == "__main__":
    main()
