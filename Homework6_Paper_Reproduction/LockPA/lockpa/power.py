"""Power model and trace acquisition.

Dynamic CMOS power in a clock cycle is dominated by switching:
    P_t = sum_n  C_n * [v_n(t) != v_n(t-1)]  + noise
with C_n (load capacitance) modelled as 1 + fanout(n).  This is the standard
Hamming-distance / toggle-count leakage model used for DPA on logic locking.
The "measured" traces come from simulating the *activated* chip (correct key
loaded in tamper-proof memory) on attacker-chosen input sequences.
"""
import numpy as np

from .bench import simulate, random_patterns


def capacitance_weights(c):
    fo = c.fanouts()
    outs = set(c.outputs)
    nets = list(c.inputs) + list(c.gates)
    return {n: 1.0 + len(fo.get(n, [])) + (1.0 if n in outs else 0.0) for n in nets}


def toggle_power(vals, weights, nets=None):
    """Per-cycle switching power for a simulated value dict (length N-1)."""
    nets = weights.keys() if nets is None else nets
    p = None
    for n in nets:
        v = vals[n]
        t = (v[1:] ^ v[:-1]).astype(np.float32) * weights[n]
        p = t if p is None else p + t
    return p


def acquire_traces(c, key, n_traces, noise_rel, rng, patterns=None):
    """Return (patterns[N+1, #PI], traces[N], snr).

    noise_rel: noise standard deviation relative to the std of the noiseless
    power (0.0 = noiseless simulation, 1.0 = SNR of 1).
    """
    if patterns is None:
        patterns = random_patterns(n_traces + 1, len(c.primary_inputs), rng)
    w = capacitance_weights(c)
    clean = toggle_power(simulate(c, patterns, key), w)
    sigma = noise_rel * float(np.std(clean))
    traces = clean + rng.normal(0.0, sigma, size=clean.shape) if sigma > 0 else clean.copy()
    snr = float(np.var(clean) / sigma ** 2) if sigma > 0 else float("inf")
    return patterns, traces.astype(np.float64), snr
