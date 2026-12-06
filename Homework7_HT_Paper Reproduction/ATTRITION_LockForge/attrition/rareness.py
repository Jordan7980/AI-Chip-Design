"""
attrition/rareness.py
=====================================================================
Rare-net identification and trigger *compatibility*.

This module turns a circuit into the objects the RL agent manipulates.

Background (what ATTRITION assumes):
  * A hardware Trojan stays hidden by triggering only on a very rare
    internal condition. Attackers therefore build triggers out of
    "rare nets": nets that take a particular logic value only very
    seldom.
  * Static HT detectors exploit exactly this: they list the rare nets
    and treat them as suspicious trigger sites.
  * ATTRITION's insight: if you AND together MANY rare nets that are
    *mutually compatible* (there exists at least one input pattern that
    drives all of them to their rare value at once), you get a trigger
    that is (a) astronomically rare -> stealthy, and (b) spread across so
    many nets that a detector's finite test set essentially never
    activates it -> evasive. Finding a large mutually-compatible set is
    the combinatorial problem the RL agent solves.

Definitions implemented here
  signal probability  p1(net)   = fraction of random patterns with net==1
  rare value          rv(net)   = the value net takes with prob < theta
  rare net                       = a net that HAS a rare value (min(p1,p0) < theta)
  activation mask     m(net)     = boolean vector, True where net == rv(net)
  compatibility(set)             = OR-reduce(AND of masks) is True
                                    i.e. >=1 shared pattern among the set
=====================================================================
"""
from __future__ import annotations

import numpy as np
from .bench import Circuit, random_patterns


class RareNetPool:
    """Holds the rare nets of a circuit and supports compatibility queries.

    The activation masks are the key data structure: masks[i] is a boolean
    row over the sampled patterns, True exactly where rare-net i is at its
    rare value. Co-occurrence of rare values == bit-AND of the masks having
    any True bit. All compatibility reasoning reduces to cheap bitwise ops
    on these masks, which is how we stay CPU-only and fast.
    """

    def __init__(self, circuit: Circuit, nets, rare_values, masks, p1, stimulus=None):
        self.circuit = circuit
        self.nets: list[str] = list(nets)             # rare net names
        self.rare_values = np.asarray(rare_values, dtype=np.uint8)
        self.masks = masks                            # bool (n_rare, n_patterns)
        self.p1 = np.asarray(p1, dtype=np.float64)    # P(net==1) for each
        self.n_patterns = masks.shape[1]
        self.stimulus = stimulus                       # (n_patterns, n_inputs) uint8
        # rareness = probability of the RARE value (small number)
        self.rareness = np.where(self.rare_values == 1, self.p1, 1.0 - self.p1)

    def __len__(self):
        return len(self.nets)

    # ---- compatibility -------------------------------------------------
    def combined_mask(self, idxs) -> np.ndarray:
        """AND of the activation masks of the given rare-net indices."""
        if len(idxs) == 0:
            return np.ones(self.n_patterns, dtype=bool)
        acc = self.masks[idxs[0]].copy()
        for i in idxs[1:]:
            acc &= self.masks[i]
        return acc

    def is_compatible(self, idxs) -> bool:
        """True iff some sampled pattern drives ALL these rare nets to their
        rare value simultaneously (the trigger is satisfiable)."""
        return bool(self.combined_mask(idxs).any())

    def can_add(self, current_mask: np.ndarray, j: int) -> bool:
        """Incremental check: does adding rare net j keep the set satisfiable?
        Used by the RL environment every step (O(n_patterns))."""
        return bool((current_mask & self.masks[j]).any())

    def trigger_rareness(self, idxs) -> float:
        """Empirical probability that the AND of these rare nets is 1
        (i.e. the Trojan fires). Should be tiny for a good trigger."""
        return float(self.combined_mask(idxs).mean())

    def literal(self, j: int) -> tuple[str, int]:
        """Return (net_name, rare_value) for rare net index j."""
        return self.nets[j], int(self.rare_values[j])

    def activating_input(self, idxs):
        """Return one primary-input pattern (uint8 vector) that drives all the
        given rare nets to their rare value simultaneously, or None if the set
        is incompatible in-sample. Used to prove the Trojan payload fires."""
        if self.stimulus is None:
            return None
        combined = self.combined_mask(idxs)
        if not combined.any():
            return None
        row = int(np.argmax(combined))      # first pattern that activates all
        return self.stimulus[row].copy()


def compute_signal_probabilities(circuit: Circuit, n_patterns: int,
                                 rng: np.random.Generator):
    """Monte-Carlo estimate of P(net==1) for every net, plus the simulated
    value matrix we reuse to build activation masks.

    Returns (p1 dict, values dict, X stimulus).
    """
    X = random_patterns(n_patterns, len(circuit.inputs), rng)
    values = circuit.simulate(X)
    p1 = {net: float(values[net].mean()) for net in circuit.nets}
    return p1, values, X


def build_rare_pool(circuit: Circuit, theta: float = 0.1,
                    n_patterns: int = 10000, seed: int = 42,
                    restrict_to_internal: bool = True,
                    max_nets: int | None = None,
                    min_activations: int = 1) -> RareNetPool:
    """Identify rare nets and package them into a RareNetPool.

    Parameters
    ----------
    theta : rareness threshold. A net is rare if min(P1, P0) < theta.
            The paper sweeps thresholds; 0.1 is a standard default.
    n_patterns : number of random patterns for probability estimation.
    restrict_to_internal : only consider gate-output nets as trigger sites
            (primary inputs/outputs are not used as HT trigger taps).
    max_nets : optional cap (keep the rarest N) to bound RL action space.
    min_activations : drop rare nets that never reach their rare value in the
            sample (all-False mask). Such nets cannot be checked for
            compatibility by simulation and are useless as trigger inputs.
    """
    rng = np.random.default_rng(seed)
    p1, values, stimulus = compute_signal_probabilities(circuit, n_patterns, rng)

    candidates = circuit.internal_nets() if restrict_to_internal else circuit.nets

    rare_names, rare_vals, rare_p1 = [], [], []
    for net in candidates:
        p = p1[net]
        if p < theta:                 # rarely 1
            rare_names.append(net); rare_vals.append(1); rare_p1.append(p)
        elif p > 1.0 - theta:         # rarely 0
            rare_names.append(net); rare_vals.append(0); rare_p1.append(p)

    if not rare_names:
        raise ValueError(
            f"No rare nets found at theta={theta}. Try a larger theta.")

    # Sort rarest-first so an optional cap keeps the most interesting nets.
    rareness = [v if rv == 1 else 1.0 - v
                for v, rv in zip(rare_p1, rare_vals)]
    order = np.argsort(rareness)
    if max_nets is not None:
        order = order[:max_nets]

    rare_names = [rare_names[i] for i in order]
    rare_vals = [rare_vals[i] for i in order]
    rare_p1 = [rare_p1[i] for i in order]

    # Build boolean activation masks: True where net == its rare value.
    masks = np.empty((len(rare_names), n_patterns), dtype=bool)
    for i, (net, rv) in enumerate(zip(rare_names, rare_vals)):
        col = values[net].astype(bool)
        masks[i] = col if rv == 1 else ~col

    # Drop rare nets that never activate in the sample: their mask is all
    # False, so compatibility with them can never be established and they
    # would only pollute the action space.
    keep = masks.sum(axis=1) >= min_activations
    if not keep.all():
        masks = masks[keep]
        rare_names = [n for n, k in zip(rare_names, keep) if k]
        rare_vals = [v for v, k in zip(rare_vals, keep) if k]
        rare_p1 = [p for p, k in zip(rare_p1, keep) if k]
    if not rare_names:
        raise ValueError(
            "All rare nets were too rare to activate in-sample; "
            "increase n_patterns or theta.")

    return RareNetPool(circuit, rare_names, rare_vals, masks, rare_p1,
                       stimulus=stimulus)
