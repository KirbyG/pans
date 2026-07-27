"""Entry point for a mining run as a batch job.

A run takes minutes to hours, so there is no synchronous path: the job reads
its configuration, writes findings to a destination, and exits. Callers learn
it finished from the job's own completion, not by holding a connection.

Configuration comes from the environment, which is what Cloud Run Jobs
override per execution:

    PANS_SOURCE       BigQuery table, `project.dataset.table`
    PANS_DESTINATION  BigQuery table for findings
    PANS_LEFT         comma-separated columns, or `*` for every mineable column
    PANS_RIGHT        comma-separated columns, or `*`
    PANS_MIN_SUPPORT      default 0.01
    PANS_MIN_UNCOVERED    default 0.05
    PANS_MAX_VARS_LEFT    default 4
    PANS_MAX_VARS_RIGHT   default 4
    PANS_EXPLORE_PATIENCE default 0, off
    PANS_EXPLORE_ROUNDS   default 1
    PANS_SWEEP            comma-separated values, one per parallel task
    PANS_SWEEP_OVER       which variable the sweep sets, default patience

Naming the same columns on both sides, or `*` for both, is how per-pair
attribute disjointness is requested.
"""

import json
import os
import sys
import time
from dataclasses import dataclass

from pans.mining import MiningParameters


@dataclass(frozen=True)
class JobConfig:
    source: str
    destination: str
    left: str
    right: str
    parameters: MiningParameters

    @classmethod
    def from_environment(cls, environment=None) -> "JobConfig":
        env = dict(os.environ if environment is None else environment)

        # A parameter sweep runs as one execution of many tasks: PANS_SWEEP
        # lists the values, and each task takes the one at its own index. The
        # destination is suffixed to match, so results do not overwrite.
        sweep = env.get("PANS_SWEEP", "").strip()
        if sweep:
            values = [v.strip() for v in sweep.split(",") if v.strip()]
            index = int(env.get("CLOUD_RUN_TASK_INDEX", 0))
            if index >= len(values):
                raise ValueError(f"task {index} has no value in a sweep of {len(values)}")
            name = env.get("PANS_SWEEP_OVER", "PANS_EXPLORE_PATIENCE")
            env[name] = values[index]
            destination = env.get("PANS_DESTINATION", "")
            stem, _, suffix = destination.rpartition(".")
            env["PANS_DESTINATION"] = (
                f"{stem}-{name.split('_')[-1].lower()}{values[index]}.{suffix}"
            )
        missing = [k for k in ("PANS_SOURCE", "PANS_DESTINATION") if not env.get(k)]
        if missing:
            raise ValueError(f"missing required configuration: {', '.join(missing)}")

        return cls(
            source=env["PANS_SOURCE"],
            destination=env["PANS_DESTINATION"],
            left=env.get("PANS_LEFT", "*"),
            right=env.get("PANS_RIGHT", "*"),
            parameters=MiningParameters(
                min_support=float(env.get("PANS_MIN_SUPPORT", 0.01)),
                min_support_floor=int(env.get("PANS_MIN_SUPPORT_FLOOR", 20)),
                explore_patience=int(env.get("PANS_EXPLORE_PATIENCE", 0)),
                explore_rounds=int(env.get("PANS_EXPLORE_ROUNDS", 1)),
                min_uncovered=float(env.get("PANS_MIN_UNCOVERED", 0.05)),
                max_variables_left=int(env.get("PANS_MAX_VARS_LEFT", 4)),
                max_variables_right=int(env.get("PANS_MAX_VARS_RIGHT", 4)),
            ),
        )

    def columns(self, available: list[str]) -> tuple[list[str], list[str]]:
        def resolve(spec: str) -> list[str]:
            if spec.strip() == "*":
                return list(available)
            names = [name.strip() for name in spec.split(",") if name.strip()]
            unknown = [name for name in names if name not in available]
            if unknown:
                raise ValueError(f"columns not in the source table: {unknown}")
            return names

        return resolve(self.left), resolve(self.right)


def describe(config: JobConfig, resolved: dict) -> str:
    """The record that makes a run reproducible.

    Resolved parameters rather than supplied ones: a default nobody set is
    still a parameter that determined the result.
    """
    return json.dumps(
        {
            "source": config.source,
            "destination": config.destination,
            "left": config.left,
            "right": config.right,
            "resolved_parameters": resolved,
        },
        sort_keys=True,
    )


def main(argv=None) -> int:
    try:
        config = JobConfig.from_environment()
    except ValueError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2

    from pans.search import GreedyMiner
    from pans.warehouse import as_records, read_columns, write_records

    started = time.monotonic()
    columns, mineable = read_columns(config.source)
    print(f"read {len(columns)} columns, {len(mineable)} mineable, from {config.source}")

    try:
        left, right = config.columns(mineable)
    except ValueError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2

    miner = GreedyMiner.from_arrays(columns)
    found = miner.mine(left, right, config.parameters)
    elapsed = time.monotonic() - started

    resolved = {**miner.resolved_parameters(), "elapsed_seconds": f"{elapsed:.1f}"}
    written = write_records(config.destination, as_records(found, config.source, resolved))

    print(describe(config, resolved))
    print(f"{len(found)} redescriptions in {elapsed:.0f}s -> {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
