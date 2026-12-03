"""Functional validation and the provable-security quantities.

Provable DPA resilience (our reconstruction of the paper's argument)
--------------------------------------------------------------------
Let eps_i = Pr_x[ flipping key bit i (away from the correct key) changes a
primary output ]  -  the fraction of inputs the key bit "sensitises".
For a point-function scheme (SARLock, SFLL-HD) the key never touches the
original logic; it only reaches the protected output through the flip
signal.  So under the functional leakage model, in a cycle where neither the
previous nor the current input is sensitised, both key hypotheses predict
exactly the same switching, and the trace carries no information about K_i.
Hence, per trace,

        I(K_i ; P_t | X)  <=  Pr[a sensitised pattern in the cycle]  <=  2 * eps_i   (bits)

and with N traces  I(K_i ; P^N | X^N) <= 2 N eps_i.  Recovering K_i needs
about 1 bit of information, so the attacker needs   N >= 1 / (2 eps_i)  traces.

The same eps measures SAT-attack resilience: a distinguishing input pattern
(DIP) can only rule out keys that it sensitises, so the expected number of
SAT iterations is ~ 1/eps.  Point-function schemes (SARLock, SFLL-HD) have
eps ~ 2^-k, which makes them SAT-resilient *and* DPA-resilient; RLL/FLL have
eps ~ 0.1-0.5, which makes them weak against both.
"""
from math import comb, log2

import numpy as np

from .bench import outputs, random_patterns


def validate(orig, locked, key, n_patterns=4096, n_wrong=32, seed=0):
    """Equivalence with the correct key + output corruption for wrong keys."""
    rng = np.random.default_rng(seed)
    pats = random_patterns(n_patterns, len(orig.primary_inputs), rng)
    ref = outputs(orig, pats)
    ok = bool((outputs(locked, pats, key) == ref).all())
    oer, hd = [], []
    for _ in range(n_wrong):
        wk = rng.integers(0, 2, size=len(key))
        if list(wk) == list(key):
            continue
        diff = outputs(locked, pats, wk) != ref
        oer.append(diff.any(1).mean())
        hd.append(diff.mean())
    return {"equivalent": ok, "OER_wrong_key": float(np.mean(oer)),
            "HD_wrong_key": float(np.mean(hd))}


def empirical_epsilon(locked, key, n_patterns=20000, seed=0):
    """eps_i measured by simulation: fraction of random inputs for which
    flipping key bit i changes at least one primary output."""
    rng = np.random.default_rng(seed)
    pats = random_patterns(n_patterns, len(locked.primary_inputs), rng)
    base = outputs(locked, pats, key)
    eps = []
    for i in range(len(key)):
        kf = list(key); kf[i] ^= 1
        eps.append(float((outputs(locked, pats, kf) != base).any(1).mean()))
    return eps


def analytic_epsilon(scheme, k, h=0):
    """Exact eps for the point-function schemes."""
    if scheme == "sarlock":
        return 2.0 ** -k                       # only X == K' is affected
    if scheme == "sfll-hd":
        return 2.0 * comb(k, h) / 2.0 ** k     # HD(x,K)=h  xor  HD(x,K')=h
    raise ValueError(scheme)


def mi_bound_bits(eps):
    return min(1.0, 2.0 * eps)


def traces_needed(eps):
    return float("inf") if eps == 0 else 1.0 / (2.0 * eps)


def log2_or_inf(x):
    return log2(x) if x > 0 and x != float("inf") else float("inf")
