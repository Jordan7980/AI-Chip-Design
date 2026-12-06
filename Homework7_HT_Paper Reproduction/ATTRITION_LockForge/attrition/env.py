"""
attrition/env.py
=====================================================================
The reinforcement-learning environment (the MDP) from ATTRITION.

We model trigger construction as a sequential decision process, exactly
as the paper does: the agent starts from one rare net and repeatedly
*adds* another rare net, trying to grow the largest possible set of
MUTUALLY-COMPATIBLE rare nets. A large compatible set = a stealthy,
hard-to-detect trigger.

MDP definition (mapping to the paper)
-------------------------------------------------------------------
STATE
    A fixed-length vector describing the current partial trigger:
      [ selected multi-hot (n_rare) | still-addable mask (n_rare)
        | n_selected/target | fraction of candidates still compatible ]
    "still-addable" is the crucial signal: it tells the policy which
    nets remain simultaneously-satisfiable with everything picked so far.

ACTION
    Discrete: pick one of the n_rare rare nets to add next. Actions that
    are already selected or incompatible are masked out (invalid-action
    masking), so the agent only ever chooses a *legal* extension.

REWARD
    Positive and proportional to the size of the compatible set, matching
    the paper ("reward proportional to the size of the compatible trigger
    rare nets"). Concretely: +1 for each compatible net successfully added,
    with a bonus for reaching the target trigger size. An episode that can
    no longer grow ends; there is no reward for illegal moves because they
    are masked away.

TERMINATION
    (a) the trigger reaches the target size T, or
    (b) no compatible net can be added (dead end).

This is a faithful, self-contained re-creation. The one modelling
substitute vs. the paper: compatibility is checked by shared-pattern
simulation (fast, CPU-only) rather than an exact SAT call. For rare-net
conjunctions this is an accurate and standard approximation.
=====================================================================
"""
from __future__ import annotations

import numpy as np
from .rareness import RareNetPool


class TriggerEnv:
    def __init__(self, pool: RareNetPool, target_size: int = 4,
                 seed: int = 0, size_bonus: float = 2.0):
        self.pool = pool
        self.n = len(pool)
        self.target = int(target_size)
        self.size_bonus = float(size_bonus)
        self.rng = np.random.default_rng(seed)

        # State layout (precomputed sizes).
        # selected(n) + addable(n) + [progress, frac_addable]
        self.obs_dim = 2 * self.n + 2
        self.act_dim = self.n

        self.reset()

    # ------------------------------------------------------------------ #
    def reset(self, start: int | None = None):
        """Begin a new episode from a single random (or given) rare net."""
        if start is None:
            start = int(self.rng.integers(0, self.n))
        self.selected = [start]
        self.cur_mask = self.pool.masks[start].copy()   # patterns still alive
        self._refresh_addable()
        self.done = False
        return self._obs()

    def _refresh_addable(self):
        """A net is addable if it is not already selected AND adding it keeps
        the set satisfiable (shared pattern survives). Vectorized over all
        rare nets: AND each candidate mask with the current alive-pattern
        mask and test for any survivor."""
        alive = self.cur_mask                     # (n_patterns,)
        # overlap[j] = number of alive patterns where net j is at rare value
        overlap = self.pool.masks @ alive.astype(np.uint32)   # (n,) matmul
        addable = overlap > 0
        addable_arr = np.asarray(addable).ravel()
        for s in self.selected:
            addable_arr[s] = False
        self.addable = addable_arr

    # ------------------------------------------------------------------ #
    def legal_actions(self) -> np.ndarray:
        """Boolean mask of valid actions for invalid-action masking."""
        return self.addable

    def _obs(self) -> np.ndarray:
        sel = np.zeros(self.n, dtype=np.float32)
        sel[self.selected] = 1.0
        add = self.addable.astype(np.float32)
        progress = len(self.selected) / self.target
        frac_add = add.mean() if self.n else 0.0
        return np.concatenate([sel, add,
                               np.array([progress, frac_add], dtype=np.float32)])

    # ------------------------------------------------------------------ #
    def step(self, action: int):
        """Add rare net `action` to the trigger.

        Returns (obs, reward, done, info). Assumes `action` is legal (the
        agent samples only from legal_actions()).
        """
        if self.done:
            raise RuntimeError("step() called on a finished episode")

        # Defensive: an illegal action yields a small penalty and ends the
        # episode. With proper action masking this never triggers.
        if not self.addable[action]:
            self.done = True
            return self._obs(), -1.0, True, {"illegal": True,
                                             "size": len(self.selected)}

        self.selected.append(int(action))
        self.cur_mask &= self.pool.masks[action]
        self._refresh_addable()

        size = len(self.selected)
        # Reward proportional to compatible-set growth (paper's reward shape).
        reward = 1.0

        if size >= self.target:
            reward += self.size_bonus          # reached a full stealthy trigger
            self.done = True
        elif not self.addable.any():
            self.done = True                   # dead end, cannot grow further

        info = {"size": size,
                "rareness": self.pool.trigger_rareness(self.selected)}
        return self._obs(), reward, self.done, info

    # ------------------------------------------------------------------ #
    def greedy_rollout(self) -> list[int]:
        """A non-RL baseline: always add the still-addable net with the
        smallest remaining overlap (most constraining first). Useful to show
        the RL policy is doing something a simple heuristic cannot."""
        self.reset()
        while not self.done and self.addable.any():
            cand = np.where(self.addable)[0]
            overlaps = (self.pool.masks[cand] & self.cur_mask).sum(axis=1)
            self.step(int(cand[np.argmin(overlaps)]))
        return list(self.selected)


def random_compatible_rollout(pool: RareNetPool, target_size: int,
                              rng: np.random.Generator) -> list[int]:
    """Random baseline that STILL respects compatibility (random legal
    moves). This isolates the value of the *policy* from the value of the
    compatibility constraint."""
    env = TriggerEnv(pool, target_size=target_size, seed=int(rng.integers(1 << 30)))
    env.reset(start=int(rng.integers(0, len(pool))))
    while not env.done and env.addable.any():
        legal = np.where(env.addable)[0]
        env.step(int(rng.choice(legal)))
    return list(env.selected)
