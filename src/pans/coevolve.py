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
    novelty_neighbours: int = 15
    """k in the mean-distance-to-k-nearest novelty measure."""
    novelty_archive: int = 400
    """Cap on remembered behaviours, sampled down when exceeded."""
    use_novelty: bool = True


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

    def novelty(self, masks, remembered) -> np.ndarray:
        """Mean Jaccard distance to the k nearest behaviours seen.

        Distance is measured against the current population together with the
        archive, so a description is novel when its extent is unlike anything
        the run has produced, not merely unlike its contemporaries.
        """
        live = [m for m in masks if m is not None]
        if not live:
            return np.zeros(len(masks))
        pool = np.array(live + remembered, dtype=np.uint8)
        current = np.array([m if m is not None else live[0] for m in masks], dtype=np.uint8)

        intersect = current @ pool.T
        sizes_a = current.sum(1)[:, None]
        sizes_b = pool.sum(1)[None, :]
        union = np.maximum(sizes_a + sizes_b - intersect, 1)
        distance = 1.0 - intersect / union

        k = min(self.settings.novelty_neighbours, pool.shape[0] - 1)
        if k < 1:
            return np.zeros(len(masks))
        nearest = np.partition(distance, k, axis=1)[:, :k]
        scores = nearest.mean(1)
        return np.array([s if m is not None else 0.0 for s, m in zip(scores, masks, strict=True)])

    def remember(self, masks, remembered, novelty):
        """Admit the more novel behaviours, keeping the archive bounded."""
        if len(novelty) == 0:
            return remembered
        bar = float(np.median(novelty))
        for mask, score in zip(masks, novelty, strict=True):
            if mask is not None and score >= bar:
                remembered.append(mask)
        if len(remembered) > self.settings.novelty_archive:
            remembered[:] = self.rng.sample(remembered, self.settings.novelty_archive)
        return remembered

    @staticmethod
    def _fronts(quality, novelty):
        """Pareto fronts over two objectives, both maximised."""
        order = sorted(range(len(quality)), key=lambda i: (-quality[i], -novelty[i]))
        fronts, remaining = [], list(order)
        while remaining:
            front, ceiling = [], -np.inf
            leftover = []
            for i in remaining:
                if novelty[i] >= ceiling:
                    front.append(i)
                    ceiling = novelty[i]
                else:
                    leftover.append(i)
            fronts.append(front)
            remaining = leftover
        return fronts

    def breed(self, scored, novelty):
        quality = [s for s, _, _ in scored]
        population = [d for _, d, _ in scored]

        if self.settings.use_novelty:
            ranked = []
            for front in self._fronts(quality, novelty):
                ranked.extend(front)
            ordered = [population[i] for i in ranked]
        else:
            ordered = [d for _, d, _ in sorted(scored, key=lambda x: -x[0])]

        elite = ordered[: max(2, len(ordered) // 5)]
        children = list(elite)
        while len(children) < self.settings.population:
            child = self.crossover(self.rng.choice(elite), self.rng.choice(ordered))
            if self.rng.random() < self.settings.mutation_rate:
                child = self.mutate(child)
            children.append(child)
        return children

    def run(self) -> list[Redescription]:
        left = [self.random_description() for _ in range(self.settings.population)]
        right = [self.random_description() for _ in range(self.settings.population)]
        seen_left: list[np.ndarray] = []
        seen_right: list[np.ndarray] = []

        for _ in range(self.settings.generations):
            sample_r = self.rng.sample(right, min(self.settings.partners, len(right)))
            masks_r = [self.extent(d) for d in sample_r]
            masks_r = [m if self.admissible(m) else None for m in masks_r]
            left_scored = self.score(left, sample_r, masks_r)

            sample_l = self.rng.sample(left, min(self.settings.partners, len(left)))
            masks_l = [self.extent(d) for d in sample_l]
            masks_l = [m if self.admissible(m) else None for m in masks_l]
            right_scored = self.score(right, sample_l, masks_l)

            left_masks = [m for _, _, m in left_scored]
            right_masks = [m for _, _, m in right_scored]
            novel_left = self.novelty(left_masks, seen_left)
            novel_right = self.novelty(right_masks, seen_right)
            self.remember(left_masks, seen_left, novel_left)
            self.remember(right_masks, seen_right, novel_right)

            left = self.breed(left_scored, novel_left)
            right = self.breed(right_scored, novel_right)

        return sorted(self.archive.values(), key=lambda r: -r.jaccard)
