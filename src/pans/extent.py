"""Extents: the set of rows a description selects.

An extent is a boolean mask over the rows of a table, one entry per entity.
Descriptions are compared only through their extents, so every similarity
question reduces to set algebra on these masks.
"""

import numpy as np

type Extent = np.ndarray


def support(extent: Extent) -> int:
    """Number of rows the description selects."""
    return int(np.count_nonzero(extent))


def jaccard(left: Extent, right: Extent) -> float:
    """Jaccard index of two extents: |A and B| / |A or B|.

    Two empty extents have no meaningful overlap, so this returns 0.0 rather
    than dividing by zero. Callers should be excluding empty extents anyway --
    a description selecting nothing is not a finding.
    """
    union = np.count_nonzero(left | right)
    if union == 0:
        return 0.0
    return float(np.count_nonzero(left & right)) / union
