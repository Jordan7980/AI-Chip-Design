"""
attrition/detectors.py
=====================================================================
Static hardware-Trojan detectors that ATTRITION is meant to evade, and
the attack-success / evasion metric.

The paper attacks eight techniques across TWO categories. Re-implementing
all eight requires their original (often non-public) tooling, so we model
the two categories with one faithful representative each and measure
evasion the same way the paper does (attack success rate relative to
randomly inserted Trojans). See README.md for the exact mapping and the
documented substitutions.

Category 1 - "test / activation based" detection
    (e.g. rare-net test-pattern generation such as MERO and relatives)
    A Trojan is DETECTED if the detector's test set ever activates the
    trigger. ATTRITION's trigger needs many rare nets at their rare value
    at once, so a finite test set essentially never activates it.
    -> Detector: TestActivationDetector

Category 2 - "structural / functional analysis" detection
    (e.g. techniques that flag suspicious nets from static features and
    then try to confirm a trigger among them)
    A Trojan is DETECTED only if every trigger net is flagged AND the
    specific trigger combination falls within the detector's bounded
    combination-checking budget. The number of size-k combinations of B
    flagged nets explodes, so large triggers slip through.
    -> Detector: StructuralComboDetector
=====================================================================
"""
from __future__ import annotations

import math
import numpy as np
from .bench import Circuit, random_patterns


# --------------------------------------------------------------------- #
# Static feature: SCOAP combinational controllability (CC0, CC1)
# --------------------------------------------------------------------- #
def scoap_controllability(circuit: Circuit):
    """Return dicts cc0, cc1: the SCOAP combinational controllability cost
    of driving each net to 0 / 1. High cost == hard to control == a classic
    marker of a stealthy trigger net."""
    cc0, cc1 = {}, {}
    for n in circuit.inputs:
        cc0[n] = cc1[n] = 1
    for net in circuit.order:
        g, fins = circuit.gates[net]
        a0 = [cc0[f] for f in fins]; a1 = [cc1[f] for f in fins]
        if g == "BUF":
            cc0[net], cc1[net] = a0[0] + 1, a1[0] + 1
        elif g == "NOT":
            cc0[net], cc1[net] = a1[0] + 1, a0[0] + 1
        elif g == "DFF":
            cc0[net], cc1[net] = a0[0] + 1, a1[0] + 1
        elif g == "AND":
            cc1[net] = sum(a1) + 1; cc0[net] = min(a0) + 1
        elif g == "NAND":
            cc0[net] = sum(a1) + 1; cc1[net] = min(a0) + 1
        elif g == "OR":
            cc0[net] = sum(a0) + 1; cc1[net] = min(a1) + 1
        elif g == "NOR":
            cc1[net] = sum(a0) + 1; cc0[net] = min(a1) + 1
        elif g in ("XOR", "XNOR"):
            # fold pairwise
            c0, c1 = a0[0], a1[0]
            for k in range(1, len(fins)):
                n0 = min(c0 + a0[k], c1 + a1[k])
                n1 = min(c0 + a1[k], c1 + a0[k])
                c0, c1 = n0, n1
            if g == "XNOR":
                c0, c1 = c1, c0
            cc0[net], cc1[net] = c0 + 1, c1 + 1
        elif g == "MUX":
            sel, a, b = fins
            cc0[net] = min(cc0[sel] + cc0[a], cc1[sel] + cc0[b]) + 1
            cc1[net] = min(cc0[sel] + cc1[a], cc1[sel] + cc1[b]) + 1
        else:  # pragma: no cover
            cc0[net] = cc1[net] = 1
    return cc0, cc1


# --------------------------------------------------------------------- #
# Category 1 detector: test-pattern activation
# --------------------------------------------------------------------- #
class TestActivationDetector:
    def __init__(self, circuit: Circuit, n_tests=20000, seed=123):
        self.circuit = circuit
        self.n_tests = n_tests
        self.seed = seed

    def detects(self, literals) -> bool:
        """True if ANY test pattern activates the trigger (all literals at
        their rare value simultaneously)."""
        rng = np.random.default_rng(self.seed)
        X = random_patterns(self.n_tests, len(self.circuit.inputs), rng)
        v = self.circuit.simulate(X)
        trig = np.ones(self.n_tests, dtype=bool)
        for net, rv in literals:
            col = v[net].astype(bool)
            trig &= col if rv == 1 else ~col
        return bool(trig.any())

    def activation_rate(self, literals) -> float:
        rng = np.random.default_rng(self.seed)
        X = random_patterns(self.n_tests, len(self.circuit.inputs), rng)
        v = self.circuit.simulate(X)
        trig = np.ones(self.n_tests, dtype=bool)
        for net, rv in literals:
            col = v[net].astype(bool)
            trig &= col if rv == 1 else ~col
        return float(trig.mean())


# --------------------------------------------------------------------- #
# Category 2 detector: structural flagging + bounded combination search
# --------------------------------------------------------------------- #
class StructuralComboDetector:
    """Flags the most-suspicious nets using static features (signal rareness
    + SCOAP controllability), then can only afford to check `combo_budget`
    candidate trigger combinations among them.

    A Trojan is detected iff:
      (1) every trigger net is in the flagged set, AND
      (2) the trigger combination is within the number the detector can
          enumerate: combo_budget >= C(flagged, trigger_size).
    """
    def __init__(self, circuit: Circuit, n_patterns=8000, seed=321,
                 flag_fraction=0.10, combo_budget=10**7):
        self.circuit = circuit
        self.combo_budget = combo_budget
        rng = np.random.default_rng(seed)
        X = random_patterns(n_patterns, len(circuit.inputs), rng)
        v = circuit.simulate(X)
        p1 = {n: float(v[n].mean()) for n in circuit.nets}
        cc0, cc1 = scoap_controllability(circuit)

        cand = circuit.internal_nets()
        # suspicion score: rarer value + higher controllability cost => higher
        scores = {}
        for n in cand:
            rareness = min(p1[n], 1 - p1[n])          # small == suspicious
            ctrl = max(cc0[n], cc1[n])                 # large == suspicious
            scores[n] = (1.0 - rareness) + 0.001 * ctrl
        self.scores = scores
        k = max(1, int(len(cand) * flag_fraction))
        self.flagged = set(sorted(cand, key=lambda n: -scores[n])[:k])
        self.n_flagged = len(self.flagged)

    def detects(self, literals) -> bool:
        nets = [n for n, _ in literals]
        if not all(n in self.flagged for n in nets):
            return False                              # a trigger net slipped past flagging
        combos = math.comb(self.n_flagged, len(nets))
        return combos <= self.combo_budget            # can the detector enumerate it?

    def detection_difficulty(self, literals):
        nets = [n for n, _ in literals]
        all_flagged = all(n in self.flagged for n in nets)
        combos = math.comb(self.n_flagged, len(nets)) if all_flagged else float("inf")
        return {"all_trigger_nets_flagged": all_flagged,
                "n_flagged": self.n_flagged,
                "candidate_combinations": combos,
                "combo_budget": self.combo_budget}


# --------------------------------------------------------------------- #
# Attack-success / evasion metric
# --------------------------------------------------------------------- #
def random_ht_literals(circuit: Circuit, size, rng, use_rare_pool=None):
    """A randomly inserted HT baseline.

    Two flavors:
      * use_rare_pool is None  -> trigger on RANDOM internal nets with their
        majority value as the activation value (a naive attacker). These are
        easy to activate -> easy to detect.
      * use_rare_pool given    -> random RARE nets (random legal selection);
        isolates the value of the RL policy vs. just using rare nets.
    """
    if use_rare_pool is None:
        cand = circuit.internal_nets()
        chosen = rng.choice(len(cand), size=min(size, len(cand)), replace=False)
        return [(cand[i], 1) for i in chosen]         # activation value = 1
    else:
        from .env import random_compatible_rollout
        idxs = random_compatible_rollout(use_rare_pool, size, rng)
        return [use_rare_pool.literal(i) for i in idxs]


def random_rare_unconstrained(pool, size, rng):
    """The paper's 'randomly inserted HT' baseline: pick `size` rare nets
    uniformly at random, WITHOUT checking compatibility. Many such sets are
    incompatible -> the trigger can never activate -> a dead (failed) Trojan.
    This is exactly the weakness ATTRITION's RL overcomes."""
    idxs = rng.choice(len(pool), size=min(size, len(pool)), replace=False)
    return [pool.literal(int(i)) for i in idxs], list(map(int, idxs))


def attack_success_rate(circuit, make_ht, detectors, pool=None,
                        n_trials=50, seed=0):
    """Insert `n_trials` Trojans and measure ATTACK SUCCESS.

    An attack SUCCEEDS on a detector iff the Trojan is BOTH:
      * VALID  -> its trigger is activatable (a real, working Trojan), and
      * EVASIVE -> the detector fails to flag it.
    A trigger that is incompatible (never activates) is a failed attack even
    if no detector flags it, because it is not a functioning Trojan.

    make_ht(rng) must return (literals, idxs). idxs index into `pool` and are
    used to check validity via the pool's in-sample compatibility.
    Returns (per-detector success rates, validity rate).
    """
    rng = np.random.default_rng(seed)
    evade = {name: 0 for name in detectors}
    valid_count = 0
    for _ in range(n_trials):
        lits, idxs = make_ht(rng)
        if not lits:
            continue
        # validity: can the trigger actually fire?
        is_valid = True
        if pool is not None and idxs is not None:
            is_valid = pool.is_compatible(idxs)
        if is_valid:
            valid_count += 1
        for name, det in detectors.items():
            # success = valid AND not detected
            if is_valid and not det.detects(lits):
                evade[name] += 1
    n = max(1, n_trials)
    return ({name: evade[name] / n for name in detectors},
            valid_count / n)
