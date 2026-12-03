#!/usr/bin/env python3
"""LockPA - reproduction of
   A. Sengupta, B. Mazumdar, M. Yasin, O. Sinanoglu,
   "Logic Locking With Provable Security Against Power Analysis Attacks",
   IEEE TCAD 39(4):766-778, 2020.

LockForge-style command line tool.

  lock        insert key gates (rll | fll | sarlock | sfll-hd) into a .bench
  validate    check correct-key equivalence and wrong-key corruption
  traces      simulate power traces of the activated chip
  attack      DPA / mutual-information key recovery from traces
  bound       provable-security quantities (eps, MI bound, traces needed)
  experiment  run every reproduction experiment and produce results/ + figures

Examples
  python LockPA.py lock --in benchmarks/c432.bench --out c432_rll.bench --scheme rll --k 32 --seed 42
  python LockPA.py validate --orig benchmarks/c432.bench --locked c432_rll.bench --key-file c432_rll.key
  python LockPA.py traces --locked c432_rll.bench --key-file c432_rll.key --n 2000 --noise 0.5 --out c432_rll_traces.npz
  python LockPA.py attack --locked c432_rll.bench --traces c432_rll_traces.npz --key-file c432_rll.key
  python LockPA.py bound --locked c432_rll.bench --key-file c432_rll.key --scheme rll
  python LockPA.py experiment --preset quick
"""
import argparse
import json
import os
import sys

import numpy as np

from lockpa.attack import dpa_attack, key_recovery_rate
from lockpa.bench import key_to_str, read_bench, str_to_key, write_bench
from lockpa.locking import lock
from lockpa.metrics import (analytic_epsilon, empirical_epsilon, mi_bound_bits,
                            traces_needed, validate)
from lockpa.power import acquire_traces

HERE = os.path.dirname(os.path.abspath(__file__))


def _key(a):
    if getattr(a, "key", None):
        return str_to_key(a.key)
    with open(a.key_file) as f:
        return str_to_key(f.read())


def cmd_lock(a):
    c = read_bench(a.inp)
    L, key = lock(c, a.scheme, a.k, seed=a.seed, h=a.h)
    write_bench(L, a.out, header=f"LockPA {a.scheme} k={len(key)} seed={a.seed} (from {os.path.basename(a.inp)})")
    kf = os.path.splitext(a.out)[0] + ".key"
    with open(kf, "w") as f:
        f.write(key_to_str(key) + "\n")
    print(f"locked netlist : {a.out}\nkey file       : {kf}\ncorrect key    : {key_to_str(key)}")
    print(f"gates          : {len(c.gates)} -> {len(L.gates)} "
          f"(+{100 * (len(L.gates) - len(c.gates)) / len(c.gates):.1f}%)")


def cmd_validate(a):
    r = validate(read_bench(a.orig), read_bench(a.locked), _key(a), a.patterns, seed=a.seed)
    print(json.dumps(r, indent=2))
    sys.exit(0 if r["equivalent"] else 1)


def cmd_traces(a):
    L = read_bench(a.locked)
    pats, tr, snr = acquire_traces(L, _key(a), a.n, a.noise, np.random.default_rng(a.seed))
    np.savez_compressed(a.out, patterns=pats, traces=tr)
    print(f"{a.n} traces -> {a.out}   (SNR of total power = {snr:.2f})")


def cmd_attack(a):
    L = read_bench(a.locked)
    d = np.load(a.traces)
    r = dpa_attack(L, d["patterns"], d["traces"], distinguisher=a.dist, model=a.model,
                   depth=a.depth, passes=a.passes, completions=a.completions,
                   seed=a.seed, verbose=True)
    print(f"recovered key  : {key_to_str(r['key'])}")
    if a.key or a.key_file:
        key = _key(a)
        print(f"correct key    : {key_to_str(key)}")
        print(f"key recovery   : {100 * key_recovery_rate(r['key'], key):.1f}% of bits")


def cmd_bound(a):
    L = read_bench(a.locked)
    key = _key(a)
    emp = empirical_epsilon(L, key, a.patterns)
    print(f"simulated eps per key bit: median {np.median(emp):.4g}, max {np.max(emp):.4g}")
    eps = np.median(emp)
    if a.scheme in ("sarlock", "sfll-hd"):
        eps = analytic_epsilon(a.scheme, len(key), a.h if a.scheme == "sfll-hd" else 0)
        print(f"analytic eps ({a.scheme}): {eps:.4g}")
    print(f"MI bound       : {mi_bound_bits(eps):.4g} bits / trace / key bit")
    print(f"traces needed  : >= {traces_needed(eps):.4g} per key bit")


def cmd_experiment(a):
    from lockpa.experiments import run_all
    run_all(os.path.join(HERE, "benchmarks"), a.out, a.preset, a.workers)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("lock"); s.set_defaults(f=cmd_lock)
    s.add_argument("--in", dest="inp", required=True); s.add_argument("--out", required=True)
    s.add_argument("--scheme", choices=["rll", "fll", "sarlock", "sfll-hd"], default="rll")
    s.add_argument("--k", type=int, default=32); s.add_argument("--h", type=int, default=2)
    s.add_argument("--seed", type=int, default=42)

    def keyargs(s):
        g = s.add_mutually_exclusive_group()
        g.add_argument("--key"); g.add_argument("--key-file")

    s = sp.add_parser("validate"); s.set_defaults(f=cmd_validate); keyargs(s)
    s.add_argument("--orig", required=True); s.add_argument("--locked", required=True)
    s.add_argument("--patterns", type=int, default=4096); s.add_argument("--seed", type=int, default=1)

    s = sp.add_parser("traces"); s.set_defaults(f=cmd_traces); keyargs(s)
    s.add_argument("--locked", required=True); s.add_argument("--out", required=True)
    s.add_argument("--n", type=int, default=2000); s.add_argument("--noise", type=float, default=0.0)
    s.add_argument("--seed", type=int, default=1)

    s = sp.add_parser("attack"); s.set_defaults(f=cmd_attack); keyargs(s)
    s.add_argument("--locked", required=True); s.add_argument("--traces", required=True)
    s.add_argument("--dist", choices=["mia", "cpa"], default="mia")
    s.add_argument("--model", choices=["tfo", "functional"], default="tfo")
    s.add_argument("--depth", type=int, default=None)
    s.add_argument("--passes", type=int, default=4); s.add_argument("--completions", type=int, default=8)
    s.add_argument("--seed", type=int, default=0)

    s = sp.add_parser("bound"); s.set_defaults(f=cmd_bound); keyargs(s)
    s.add_argument("--locked", required=True)
    s.add_argument("--scheme", choices=["rll", "fll", "sarlock", "sfll-hd"], required=True)
    s.add_argument("--h", type=int, default=2); s.add_argument("--patterns", type=int, default=20000)

    s = sp.add_parser("experiment"); s.set_defaults(f=cmd_experiment)
    s.add_argument("--preset", choices=["quick", "full"], default="quick")
    s.add_argument("--out", default=os.path.join(HERE, "results"))
    s.add_argument("--workers", type=int, default=4)

    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
