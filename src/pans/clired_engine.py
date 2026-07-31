"""clired behind the Miner protocol.

An external binary reached by subprocess: views are written as CSV, parameters
as a preferences file, and the emitted redescriptions are translated back into
descriptions over named columns.

Two things this adapter has to get right, both learned the hard way. Output is
read by header name, because column names and counts differ between releases.
And the positional variable numbering is carried from the same column selection
that wrote the CSVs, never re-derived, because a wrong mapping produces findings
that are syntactically valid and numerically plausible.
"""

import csv
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from pans.clired_query import to_description
from pans.mining import MiningParameters, Redescription, pans_version

EXECUTABLE = "exec_clired"

# Parameters we set explicitly rather than inheriting. max_inits in particular
# bounds how many initial candidates are expanded and so scales the result
# count almost linearly; leaving it implicit makes a run unreproducible across
# versions whose defaults differ.
DEFAULTS = {"max_inits": "100", "method_pval": "0", "mining_algo": "0"}


class ClíredError(RuntimeError):
    """clired failed, or produced output we cannot read."""


@dataclass
class ClíredMiner:
    """Runs clired as a subprocess. Implements the `Miner` protocol."""

    columns: Mapping[str, np.ndarray]
    executable: str = EXECUTABLE
    timeout: float = 3600.0
    _resolved: dict = field(default_factory=dict)

    def resolved_parameters(self) -> Mapping[str, str]:
        return dict(self._resolved)

    def mine(
        self,
        left: Sequence[str],
        right: Sequence[str],
        parameters: MiningParameters,
    ) -> list[Redescription]:
        """Mine with left descriptions from `left`, right from `right`.

        clired requires a partition: a column named on both sides would be
        available to both queries, which the format cannot express. Per-pair
        disjointness is therefore not reachable through this engine.
        """
        overlap = set(left) & set(right)
        if overlap:
            raise ValueError(f"clired needs disjoint views; {sorted(overlap)} appear on both sides")

        settings = self._settings(parameters)
        # `pans_version` is this adapter's version, not clired's. It is the one
        # that governs how the preferences were written and how `out_.queries`
        # was parsed, which is what a disagreement between two runs of the same
        # binary would be explained by. clired's own version is not reachable
        # without invoking it and is still missing from this record.
        self._resolved = {
            **settings,
            "engine": f"clired:{self.executable}",
            "pans_version": pans_version(),
        }

        with tempfile.TemporaryDirectory() as workspace:
            directory = Path(workspace)
            self._write_view(directory / "left.csv", left)
            self._write_view(directory / "right.csv", right)
            preferences = self._write_preferences(directory, settings)
            self._run(preferences)
            return self._read(directory / "out_.queries", left, right)

    def _settings(self, parameters: MiningParameters) -> dict[str, str]:
        negation = "Positive" if not parameters.allow_negation else "PositiveAndNegative"
        return {
            **DEFAULTS,
            "min_itm_in": str(parameters.min_support),
            "min_itm_out": str(parameters.min_uncovered),
            "redundancy_threshold": str(parameters.redundancy_threshold),
            "max_var_s0": str(parameters.max_variables_left),
            "max_var_s1": str(parameters.max_variables_right),
            "neg_query": negation,
            **dict(parameters.engine_options),
        }

    def _write_view(self, path: Path, names: Sequence[str]) -> None:
        rows = np.column_stack([self.columns[name] for name in names])
        with path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(names)
            writer.writerows(rows)

    def _write_preferences(self, directory: Path, settings: Mapping[str, str]) -> Path:
        root = ET.Element("root")
        entries = {
            "LHS_data": str(directory / "left.csv"),
            "RHS_data": str(directory / "right.csv"),
            # Trailing separator is load-bearing in released clired, which
            # concatenates this with out_base rather than joining paths.
            "result_rep": str(directory) + "/",
            "out_base": "out_",
            **settings,
        }
        for name, value in entries.items():
            parameter = ET.SubElement(root, "parameter")
            ET.SubElement(parameter, "name").text = name
            ET.SubElement(parameter, "value").text = str(value)

        path = directory / "preferences.xml"
        ET.ElementTree(root).write(path)
        return path

    def _run(self, preferences: Path) -> None:
        try:
            result = subprocess.run(
                [self.executable, "mine", str(preferences)],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env={"PYTHONWARNINGS": "ignore", "PATH": "/usr/bin:/bin:/usr/local/bin"},
            )
        except FileNotFoundError as exc:
            raise ClíredError(f"{self.executable} not found on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise ClíredError(f"{self.executable} exceeded {self.timeout}s") from exc
        if result.returncode != 0:
            raise ClíredError(
                f"{self.executable} exited {result.returncode}: {result.stderr[-2000:]}"
            )

    def _read(self, path: Path, left: Sequence[str], right: Sequence[str]) -> list[Redescription]:
        if not path.exists():
            raise ClíredError(f"clired wrote no output to {path}")

        view = dict(self.columns)
        found = []
        with path.open() as handle:
            for record in csv.DictReader(handle, delimiter="\t"):
                # By name: releases differ in both column names and count.
                left_query = record.get("query_LHS")
                right_query = record.get("query_RHS")
                if not left_query or not right_query:
                    raise ClíredError(f"no query columns in {sorted(record)}")

                left_description = to_description(left_query, left)
                right_description = to_description(right_query, right)
                found.append(
                    Redescription(
                        left_description,
                        right_description,
                        left_description.mask(view),
                        right_description.mask(view),
                    )
                )
        return found


def available(executable: str = EXECUTABLE) -> bool:
    """Whether clired can be invoked, for skipping tests that need it."""
    try:
        subprocess.run([executable, "--version"], capture_output=True, timeout=60)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return True


def version(executable: str = EXECUTABLE) -> str | None:
    """Installed clired version, recorded alongside results."""
    try:
        import importlib.metadata

        return importlib.metadata.version("python-clired")
    except Exception:
        return re.sub(r"\W", "", executable) or None
