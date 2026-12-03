"""Differential power analysis (DPA) on logic locking.

Threat model (paper): the attacker owns (i) the reverse-engineered locked
netlist and (ii) an activated chip whose key sits in tamper-proof memory.
He applies chosen input sequences and records one power sample per cycle.

Key recovery is divide-and-conquer, one key bit at a time:
  1. For hypothesis b in {0,1} of key bit i, predict the switching activity
     of the nets in the transitive fan-out (TFO) of key input i.  The other
     (still unknown) key bits are marginalised by averaging over random
     completions (first pass) or set to the current best guess (later passes).
  2. A distinguisher scores how well each prediction explains the measured
     traces:
        * MIA  - mutual information I(P ; L_b)  (the paper's analysis)
        * CPA  - Pearson correlation rho(P, L_b)
  3. The hypothesis with the higher score wins.
"""
import numpy as np

from .bench import simulate
from .power import capacitance_weights, toggle_power


# ------------------------------------------------------------ distinguishers
def _bin(x, bins):
    edges = np.unique(np.quantile(x, np.linspace(0, 1, bins + 1)[1:-1]))
    return np.digitize(x, edges)


def mutual_information(x, y, bins=8):
    """Plug-in MI estimate (bits) with equal-frequency binning."""
    bx, by = _bin(x, bins), _bin(y, bins)
    nx, ny = bx.max() + 1, by.max() + 1
    joint = np.zeros((nx, ny))
    np.add.at(joint, (bx, by), 1)
    joint /= joint.sum()
    px, py = joint.sum(1, keepdims=True), joint.sum(0, keepdims=True)
    nz = joint > 0
    return float(np.sum(joint[nz] * np.log2(joint[nz] / (px @ py)[nz])))


def correlation(x, y):
    if np.std(x) == 0 or np.std(y) == 0:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


DISTINGUISHERS = {"mia": mutual_information, "cpa": correlation}


# -------------------------------------------------------------------- attack
def _pred(c, patterns, key, w, nets):
    if not nets:
        return np.zeros(len(patterns) - 1)
    return toggle_power(simulate(c, patterns, key), w, nets)


def leakage_nets(c, key_input, model="tfo", depth=None):
    """Nets whose switching the attacker predicts for one key bit.

    model = "tfo"        : whole transitive fan-out of the key input
            "functional" : only nets that belong to the original design's
                           datapath (key gates + original logic + outputs);
                           nets of an added point-function comparator unit
                           (sar_*, sfll_*) are left out.  This isolates the
                           leakage caused by the key's *functional* effect.
    depth = limit the fan-out to `depth` gate levels (local DPA window).
    """
    fo = c.fanouts()
    frontier, seen, lvl = [key_input], set(), 0
    while frontier and (depth is None or lvl < depth):
        nxt = []
        for n in frontier:
            for g in fo.get(n, []):
                if g not in seen:
                    seen.add(g); nxt.append(g)
        frontier, lvl = nxt, lvl + 1
    if model == "functional":
        seen = {n for n in seen if not n.startswith(("sar_", "sfll_"))}
    return sorted(seen)


def dpa_attack(c, patterns, traces, distinguisher="mia", completions=8,
               passes=3, bins=8, seed=0, model="tfo", depth=None,
               verbose=False):
    """Recover the key of locked circuit `c` from power traces.

    Returns dict(key=[...], margin=[...], scores=[[s0, s1], ...]).
    """
    rng = np.random.default_rng(seed)
    kin = c.key_inputs
    k = len(kin)
    w = capacitance_weights(c)
    tfo = [leakage_nets(c, ki, model, depth) for ki in kin]
    dist = DISTINGUISHERS[distinguisher]
    score = (lambda p, l: dist(p, l, bins)) if distinguisher == "mia" else dist

    guess = None
    scores = np.zeros((k, 2))
    for ps in range(passes):
        new_guess = list(guess) if guess is not None else [0] * k
        for i in range(k):
            for b in (0, 1):
                if guess is None:              # marginalise unknown bits
                    pred = None
                    for _ in range(completions):
                        key = rng.integers(0, 2, size=k)
                        key[i] = b
                        l = _pred(c, patterns, key, w, tfo[i])
                        pred = l if pred is None else pred + l
                    pred = pred / completions
                else:                          # condition on current guess
                    key = np.array(new_guess)
                    key[i] = b
                    pred = _pred(c, patterns, key, w, tfo[i])
                scores[i, b] = score(traces, pred) if (len(pred) and np.std(pred) > 0) else 0.0
            if scores[i, 1] == scores[i, 0]:   # no information -> coin flip
                new_guess[i] = int(rng.integers(0, 2))
            else:
                new_guess[i] = int(scores[i, 1] > scores[i, 0])
        if verbose:
            print(f"  pass {ps + 1}: guess = {''.join(map(str, new_guess))}")
        if guess is not None and new_guess == guess:
            break
        guess = new_guess
    return {"key": guess, "margin": (scores[:, 1] - scores[:, 0]).tolist(),
            "scores": scores.tolist()}


def key_recovery_rate(guess, key):
    g, t = np.asarray(guess), np.asarray(key)
    return float(np.mean(g == t))
