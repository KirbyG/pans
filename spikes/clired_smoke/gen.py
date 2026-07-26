"""Two views over 500 entities with ONE planted correspondence.

Hidden group g covers 200 entities.
  LEFT  L0 = g with 5% flip noise   (L1..L4 are pure noise)
  RIGHT R0 = g with 5% flip noise   (R1..R4 are pure noise)
So the only real redescription is L0 <-> R0, expected Jaccard ~0.82.
"""
import numpy as np

rng = np.random.default_rng(0)
N = 500
g = np.zeros(N, dtype=int); g[rng.choice(N, 200, replace=False)] = 1

def noisy(v, p=0.05):
    flip = rng.random(len(v)) < p
    return np.where(flip, 1 - v, v)

L = {"L0": noisy(g)}
R = {"R0": noisy(g)}
for i in range(1, 5):
    L[f"L{i}"] = rng.integers(0, 2, N)
    R[f"R{i}"] = rng.integers(0, 2, N)

for name, cols in (("left", L), ("right", R)):
    with open(f"{name}.csv", "w") as f:
        f.write(",".join(cols) + "\n")
        for i in range(N):
            f.write(",".join(str(cols[c][i]) for c in cols) + "\n")

inter = ((L["L0"] == 1) & (R["R0"] == 1)).sum()
union = ((L["L0"] == 1) | (R["R0"] == 1)).sum()
print(f"planted L0<->R0: |L0|={L['L0'].sum()} |R0|={R['R0'].sum()} jaccard={inter/union:.3f}")
