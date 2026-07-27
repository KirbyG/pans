"""Two populations of descriptions, evaluated against each other.

Spike, not a finished engine. See `docs/coevolution-spike.md`.

The point of separating the populations is that a description is no longer tied
to the partner it was discovered with: it varies on its own and is scored
against whatever the other population currently holds.
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from pans.mining import Description, Junction, Literal, Redescription
from pans.predicates import NumericColumn


@dataclass
class Settings:
    population: int = 60
    generations: int = 30
    partners: int = 12
    """Opponents each individual is scored against per generation."""
    max_literals: int = 4
    mutation_rate: float = 0.3
    min_support: int = 20
    max_support: int | None = None
    seed: int = 0


def literals(description: Description) -> list[Literal]:
    if isinstance(description, Literal):
        return [description]
    return [lit for part in description.parts for lit in literals(part)]


def rebuild(parts: Sequence[Literal], op: str) -> Description:
    return parts[0] if len(parts) == 1 else Junction(op, tuple(parts))


@dataclass
class Coevolution:
    columns: Mapping[str, NumericColumn]
    settings: Settings = field(default_factory=Settings)

    def __post_init__(self):
        self.rng = random.Random(self.settings.seed)
        self.names = list(self.columns)
        self.size = next(iter(self.columns.values())).size
        self.view = {n: self._values(n) for n in self.names}
        self.archive: dict[bytes, Redescription] = {}

    def _values(self, name: str) -> np.ndarray:
        column = self.columns[name]
        out = np.full(column.size, np.nan)
        out[column.order] = np.repeat(column.values, np.diff(column.boundaries))
        return out

    # -- variation ---------------------------------------------------------

    def random_literal(self) -> Literal:
        column = self.columns[self.rng.choice(self.names)]
        lo = self.rng.randrange(column.cuts)
        hi = self.rng.randrange(lo + 1, column.cuts + 1)
        return Literal(
            column.name,
            None if lo == 0 else float(column.values[lo]),
            None if hi == column.cuts else float(column.values[hi - 1]),
        )

    def random_description(self) -> Description:
        count = self.rng.randint(1, 2)
        return rebuild([self.random_literal() for _ in range(count)], "AND")

    def mutate(self, description: Description) -> Description:
        parts = literals(description)
        choice = self.rng.random()
        if choice < 0.4 and len(parts) < self.settings.max_literals:
            parts.append(self.random_literal())
        elif choice < 0.6 and len(parts) > 1:
            parts.pop(self.rng.randrange(len(parts)))
        else:
            index = self.rng.randrange(len(parts))
            parts[index] = self.random_literal()
        op = "OR" if self.rng.random() < 0.3 else "AND"
        return rebuild(parts, op)

    def crossover(self, one: Description, other: Description) -> Description:
        a, b = literals(one), literals(other)
        cut = self.rng.randint(1, max(1, len(a)))
        child = (a[:cut] + b[cut:])[: self.settings.max_literals] or a[:1]
        # Keep a side attribute-consistent with itself, not with its partner.
        seen, unique = set(), []
        for lit in child:
            if lit.column not in seen:
                seen.add(lit.column)
                unique.append(lit)
        return rebuild(unique, "AND" if self.rng.random() < 0.7 else "OR")

    # -- evaluation --------------------------------------------------------

    def extent(self, description: Description) -> np.ndarray:
        return description.mask(self.view)

    def admissible(self, mask: np.ndarray) -> bool:
        support = int(mask.sum())
        ceiling = self.settings.max_support or self.size
        return self.settings.min_support <= support <= ceiling

    def score(self, population, opponents, opponent_masks):
        """Best Jaccard each individual reaches against a sample of opponents."""
        scored = []
        for description in population:
            mask = self.extent(description)
            if not self.admissible(mask):
                scored.append((0.0, description, None))
                continue
            best, partner = 0.0, None
            for other, other_mask in zip(opponents, opponent_masks, strict=True):
                if other_mask is None or description.columns() & other.columns():
                    continue
                union = int((mask | other_mask).sum())
                if not union:
                    continue
                jaccard = int((mask & other_mask).sum()) / union
                if jaccard > best:
                    best, partner = jaccard, (other, other_mask)
            if partner is not None:
                found = Redescription(description, partner[0], mask, partner[1])
                self.archive.setdefault(mask.tobytes() + partner[1].tobytes(), found)
            scored.append((best, description, mask))
        return scored

    def breed(self, scored):
        ranked = [d for _, d, _ in sorted(scored, key=lambda x: -x[0])]
        elite = ranked[: max(2, len(ranked) // 5)]
        children = list(elite)
        while len(children) < self.settings.population:
            child = self.crossover(self.rng.choice(elite), self.rng.choice(ranked))
            if self.rng.random() < self.settings.mutation_rate:
                child = self.mutate(child)
            children.append(child)
        return children

    def run(self) -> list[Redescription]:
        left = [self.random_description() for _ in range(self.settings.population)]
        right = [self.random_description() for _ in range(self.settings.population)]

        for _ in range(self.settings.generations):
            sample_r = self.rng.sample(right, min(self.settings.partners, len(right)))
            masks_r = [self.extent(d) for d in sample_r]
            masks_r = [m if self.admissible(m) else None for m in masks_r]
            left_scored = self.score(left, sample_r, masks_r)

            sample_l = self.rng.sample(left, min(self.settings.partners, len(left)))
            masks_l = [self.extent(d) for d in sample_l]
            masks_l = [m if self.admissible(m) else None for m in masks_l]
            right_scored = self.score(right, sample_l, masks_l)

            left = self.breed(left_scored)
            right = self.breed(right_scored)

        return sorted(self.archive.values(), key=lambda r: -r.jaccard)
