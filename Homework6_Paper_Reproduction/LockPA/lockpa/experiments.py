"""Reproduction experiments (run with:  python LockPA.py experiment --preset full).

E1  functional validation + area overhead          (correct key / wrong keys)
E2  DPA key-recovery rate vs. number of traces     (RLL, FLL, SARLock, SFLL-HD)
E3  DPA key-recovery rate vs. measurement noise
E4  key-size scaling (32 vs 64 bit) for RLL / FLL
E5  provable bound: eps, MI bound and traces needed per scheme
E6  distinguisher ablation (MIA vs CPA) and leakage-model ablation
"""
import json
import os
import time
from itertools import product
from multiprocessing import Pool

import numpy as np
import pandas as pd

from .attack import dpa_attack, key_recovery_rate
from .bench import read_bench
from .locking import lock
from .metrics import (analytic_epsilon, empirical_epsilon, mi_bound_bits,
                      traces_needed, validate)
from .power import acquire_traces

SCHEMES = ["rll", "fll", "sarlock", "sfll-hd"]
LABEL = {"rll": "RLL", "fll": "FLL", "sarlock": "SARLock", "sfll-hd": "SFLL-HD(h=2)"}
COLORS = {"rll": "#257de0", "fll": "#f47230", "sarlock": "#00b894", "sfll-hd": "#f2a600"}
MARKERS = {"rll": "o", "fll": "s", "sarlock": "^", "sfll-hd": "D"}
H = 2

PRESETS = {
    "quick": dict(benches=["c432", "c880"], traces=[250, 1000, 4000], seeds=2,
                  noise=[0.0, 1.0, 4.0], val_benches=["c432", "c880"]),
    "full": dict(benches=["c432", "c880", "c1355"], traces=[250, 500, 1000, 2000, 4000],
                 seeds=4, noise=[0.0, 0.5, 1.0, 2.0, 4.0],
                 val_benches=["c432", "c499", "c880", "c1355", "c1908"]),
}

_CACHE = {}


def _bench(bdir, name):
    if name not in _CACHE:
        _CACHE[name] = read_bench(os.path.join(bdir, name + ".bench"))
    return _CACHE[name]


def _attack_job(args):
    bdir, bench, scheme, k, n, noise, seed, dist, model = args
    c = _bench(bdir, bench)
    L, key = lock(c, scheme, k, seed=seed, h=H)
    pats, tr, snr = acquire_traces(L, key, n, noise, np.random.default_rng(1000 + seed))
    t = time.time()
    r = dpa_attack(L, pats, tr, distinguisher=dist, seed=seed, model=model,
                   passes=4, completions=8)
    return dict(bench=bench, scheme=scheme, k=len(key), traces=n, noise=noise,
                seed=seed, dist=dist, model=model,
                krr=key_recovery_rate(r["key"], key), attack_s=time.time() - t)


def _run(jobs, workers):
    with Pool(workers) as p:
        return pd.DataFrame(p.map(_attack_job, jobs, chunksize=1))


def run_all(bdir, outdir, preset="quick", workers=4, k=32):
    cfg = PRESETS[preset]
    os.makedirs(outdir, exist_ok=True)
    S = range(cfg["seeds"])
    log = {}

    # ---- E1 validation / overhead -------------------------------------
    rows = []
    for b, s in product(cfg["val_benches"], SCHEMES):
        c = _bench(bdir, b)
        L, key = lock(c, s, k, seed=0, h=H)
        v = validate(c, L, key)
        rows.append(dict(bench=b, scheme=s, k=len(key), gates_orig=len(c.gates),
                         gates_locked=len(L.gates),
                         area_overhead_pct=100 * (len(L.gates) - len(c.gates)) / len(c.gates), **v))
    e1 = pd.DataFrame(rows); e1.to_csv(f"{outdir}/E1_validation.csv", index=False)
    print(e1.to_string(index=False), flush=True)

    # ---- E2 KRR vs traces --------------------------------------------
    jobs = [(bdir, b, s, k, n, 0.0, sd, "mia", "tfo")
            for b, s, n, sd in product(cfg["benches"], SCHEMES, cfg["traces"], S)]
    jobs += [(bdir, b, s, k, n, 0.0, sd, "mia", "functional")
             for b, s, n, sd in product(cfg["benches"], ["sarlock", "sfll-hd"], cfg["traces"], S)]
    e2 = _run(jobs, workers); e2.to_csv(f"{outdir}/E2_krr_vs_traces.csv", index=False)
    print(e2.groupby(["model", "scheme", "traces"]).krr.mean().unstack().round(3), flush=True)

    # ---- E3 KRR vs noise ---------------------------------------------
    jobs = [(bdir, "c880", s, k, 2000, nz, sd, "mia", "tfo")
            for s, nz, sd in product(SCHEMES, cfg["noise"], S)]
    e3 = _run(jobs, workers); e3.to_csv(f"{outdir}/E3_krr_vs_noise.csv", index=False)
    print(e3.groupby(["scheme", "noise"]).krr.mean().unstack().round(3), flush=True)

    # ---- E4 key size --------------------------------------------------
    jobs = [(bdir, "c880", s, kk, 2000, 0.0, sd, "mia", "tfo")
            for s, kk, sd in product(["rll", "fll"], [16, 32, 64], S)]
    e4 = _run(jobs, workers); e4.to_csv(f"{outdir}/E4_keysize.csv", index=False)
    print(e4.groupby(["scheme", "k"]).krr.mean().unstack().round(3), flush=True)

    # ---- E5 provable bound -------------------------------------------
    rows = []
    for b, s in product(cfg["benches"], SCHEMES):
        c = _bench(bdir, b)
        L, key = lock(c, s, k, seed=0, h=H)
        emp = empirical_epsilon(L, key, n_patterns=20000)
        if s in ("sarlock", "sfll-hd"):
            eps = analytic_epsilon(s, len(key), H if s == "sfll-hd" else 0)
            src = "analytic"
        else:
            eps = float(np.median(emp)); src = "simulated (median over key bits)"
        rows.append(dict(bench=b, scheme=s, k=len(key), eps=eps, eps_source=src,
                         eps_simulated_max=float(np.max(emp)),
                         mi_bound_bits_per_trace=mi_bound_bits(eps),
                         traces_needed_per_bit=traces_needed(eps),
                         sat_iterations_approx=1.0 / eps if eps > 0 else float("inf")))
    e5 = pd.DataFrame(rows); e5.to_csv(f"{outdir}/E5_provable_bound.csv", index=False)
    print(e5.to_string(index=False), flush=True)

    # ---- E6 distinguisher ablation ------------------------------------
    jobs = [(bdir, "c432", s, k, 2000, 0.0, sd, d, "tfo")
            for s, d, sd in product(SCHEMES, ["mia", "cpa"], S)]
    e6 = _run(jobs, workers); e6.to_csv(f"{outdir}/E6_distinguisher.csv", index=False)
    print(e6.groupby(["scheme", "dist"]).krr.mean().unstack().round(3), flush=True)

    plot_all(outdir)
    log["preset"] = preset
    with open(f"{outdir}/run_info.json", "w") as f:
        json.dump(log, f, indent=2)


# ---------------------------------------------------------------- plotting
def _style(ax, title, xlabel, ylabel):
    ax.set_title(title, fontsize=11, color="#191919", loc="left")
    ax.set_xlabel(xlabel, color="#666666"); ax.set_ylabel(ylabel, color="#666666")
    ax.grid(True, color="#e5e5e5", linewidth=0.8); ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#bbbbbb")
    ax.tick_params(colors="#666666")


def plot_all(outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    e2 = pd.read_csv(f"{outdir}/E2_krr_vs_traces.csv")
    benches = sorted(e2.bench.unique(), key=lambda s: int(s[1:]))
    fig, axes = plt.subplots(1, len(benches), figsize=(4.6 * len(benches), 3.8), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, b in zip(axes, benches):
        d = e2[(e2.bench == b) & (e2.model == "tfo")]
        for s in SCHEMES:
            m = d[d.scheme == s].groupby("traces").krr.mean()
            ax.plot(m.index, m.values, color=COLORS[s], marker=MARKERS[s], lw=2, ms=7, label=LABEL[s])
        f = e2[(e2.bench == b) & (e2.model == "functional")].groupby("traces").krr.mean()
        ax.plot(f.index, f.values, color="#666666", ls="--", marker="x", lw=2, ms=7,
                label="SAT-resilient, functional model")
        ax.axhline(0.5, color="#191919", lw=1, ls=":")
        ax.set_xscale("log"); ax.set_ylim(0.25, 1.02)
        tv = sorted(e2.traces.unique())
        ax.set_xticks(tv); ax.set_xticklabels([str(t) for t in tv])
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        _style(ax, f"{b}: DPA (MIA) key recovery", "power traces", "key bits recovered")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, fontsize=9, frameon=False)
    fig.tight_layout(rect=(0, 0.08, 1, 1)); fig.savefig(f"{outdir}/fig_krr_vs_traces.png", dpi=160); plt.close(fig)

    e3 = pd.read_csv(f"{outdir}/E3_krr_vs_noise.csv")
    fig, ax = plt.subplots(figsize=(5.4, 3.8))
    for s in SCHEMES:
        m = e3[e3.scheme == s].groupby("noise").krr.mean()
        ax.plot(m.index, m.values, color=COLORS[s], marker=MARKERS[s], lw=2, ms=7, label=LABEL[s])
    ax.axhline(0.5, color="#191919", lw=1, ls=":")
    ax.set_ylim(0.25, 1.02)
    _style(ax, "c880, 2000 traces: effect of noise", "noise std / signal std", "key bits recovered")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout(); fig.savefig(f"{outdir}/fig_krr_vs_noise.png", dpi=160); plt.close(fig)

    e5 = pd.read_csv(f"{outdir}/E5_provable_bound.csv")
    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    sub = e5.groupby("scheme").traces_needed_per_bit.median().reindex(SCHEMES)
    vals = np.log10(np.maximum(sub.values, 1.0))       # < 1 trace means "1 trace is enough"
    ax.bar([LABEL[s] for s in SCHEMES], vals, color=[COLORS[s] for s in SCHEMES],
           width=0.6, edgecolor="white", linewidth=2)
    for i, (v, raw) in enumerate(zip(vals, sub.values)):
        ax.text(i, v + 0.2, "~1" if raw <= 10 else f"{raw:.1e}", ha="center", color="#191919", fontsize=9)
    _style(ax, "Lower bound on traces per key bit, N >= 1/(2·eps)", "", "log10(traces needed)")
    fig.tight_layout(); fig.savefig(f"{outdir}/fig_traces_needed.png", dpi=160); plt.close(fig)
