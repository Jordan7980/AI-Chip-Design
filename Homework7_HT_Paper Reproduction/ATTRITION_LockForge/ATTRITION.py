#!/usr/bin/env python3
"""
ATTRITION.py  --  LockForge-style CLI reproduction of

    "ATTRITION: Attacking Static Hardware Trojan Detection Techniques
     Using Reinforcement Learning"   (Gohil, Guo, Patnaik, Rajendran, CCS 2022)

This mirrors the LockForge toolkit convention: one self-contained Python
tool that reads a .bench netlist, performs its technique, and writes the
transformed netlist plus a key/trigger file and a history/analysis JSON,
with a separate validation step -- all CPU-only.

Sub-commands
------------
  insert    Find an evasive rare-net Trojan trigger with PPO and splice the
            Trojan into the netlist.
            e.g.  python ATTRITION.py insert --in benchmarks/c3540.bench \\
                      --out outputs/c3540_ht.bench --trigger-size 12 \\
                      --theta 0.05 --iters 40 --seed 42

  validate  Prove the inserted Trojan is correct: functionally identical to
            the original when idle, and flips the victim output when the
            trigger is satisfied (directed activation).
            e.g.  python ATTRITION.py validate --orig benchmarks/c3540.bench \\
                      --locked outputs/c3540_ht.bench \\
                      --trigger outputs/c3540_ht_trigger.json

  detect    Run the two static-detector categories and report ATTACK SUCCESS
            of the ATTRITION Trojan vs. random-HT baselines (reproduces the
            paper's "success rate vs. randomly inserted HTs" comparison).
            e.g.  python ATTRITION.py detect --in benchmarks/c3540.bench \\
                      --trigger-size 12 --theta 0.05 --iters 40 --seed 42
"""
import argparse
import json
import os
import sys
import time

import numpy as np

from attrition.bench import Circuit
from attrition.rareness import build_rare_pool
from attrition.env import TriggerEnv, random_compatible_rollout
from attrition.train import train_ppo, _run_episode
from attrition.trojan import insert_trojan, verify_payload
from attrition import detectors as D


# --------------------------------------------------------------------- #
def _stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def _build_pool(args, circuit):
    return build_rare_pool(circuit, theta=args.theta, n_patterns=args.patterns,
                           seed=args.seed, max_nets=args.max_nets)


# --------------------------------------------------------------------- #
def cmd_insert(args):
    t0 = time.time()
    circuit = Circuit.from_file(getattr(args, "in"))
    print(f"[ATTRITION] loaded {getattr(args,'in')}  {circuit}")

    pool = _build_pool(args, circuit)
    print(f"[ATTRITION] rare nets at theta={args.theta}: {len(pool)} "
          f"(rarest value prob = {pool.rareness.min():.4f})")
    if len(pool) < args.trigger_size:
        print(f"[warn] only {len(pool)} rare nets < trigger-size "
              f"{args.trigger_size}; lower --trigger-size or raise --theta.",
              file=sys.stderr)

    print(f"[ATTRITION] training PPO (iters={args.iters}, "
          f"episodes/iter={args.episodes}) ...")
    best, model, history = train_ppo(
        pool, target_size=args.trigger_size, iterations=args.iters,
        episodes_per_iter=args.episodes, hidden=args.hidden, lr=args.lr,
        c_e=args.entropy, seed=args.seed, verbose=True)

    if not best:
        print("[ATTRITION] FAILED to find a compatible trigger.", file=sys.stderr)
        sys.exit(2)

    literals = [pool.literal(i) for i in best]
    rareness = pool.trigger_rareness(best)
    payload = args.payload_output or circuit.outputs[0]
    locked_text, meta = insert_trojan(circuit, literals, payload_output=payload)

    # ---- write outputs (LockForge style) ---------------------------------
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        f.write(locked_text)

    stem = os.path.join(os.path.dirname(args.out), _stem(args.out))
    trig_json = stem + "_trigger.json"
    trig_txt = stem + "_trigger.txt"
    hist_json = stem + "_history.json"

    # Save a directed activating input so `validate` can prove the payload.
    act = pool.activating_input(best)
    trigger_record = {
        "benchmark": getattr(args, "in"),
        "trigger_size": len(literals),
        "trigger_literals": [{"net": n, "rare_value": int(v)} for n, v in literals],
        "trigger_net": meta["trigger_net"],
        "payload_output": meta["payload_output"],
        "empirical_rareness": rareness,
        "theta": args.theta,
        "patterns": args.patterns,
        "seed": args.seed,
        "activating_input": None if act is None else act.tolist(),
        "input_order": circuit.inputs,
    }
    with open(trig_json, "w") as f:
        json.dump(trigger_record, f, indent=2)
    with open(trig_txt, "w") as f:
        f.write(f"# ATTRITION Trojan trigger for {getattr(args,'in')}\n")
        f.write(f"# trigger fires (=1) only when ALL literals hold:\n")
        for n, v in literals:
            f.write(f"{n} == {v}\n")
        f.write(f"\n# empirical activation probability ~ {rareness:.3e}\n")
        f.write(f"# payload: {meta['payload_output']} = "
                f"XOR(original, {meta['trigger_net']})\n")
    with open(hist_json, "w") as f:
        json.dump(history, f, indent=2)

    _maybe_plot_history(history, stem + "_history.png")

    print("\n[ATTRITION] ===== results =====")
    print(f"  locked netlist : {args.out}")
    print(f"  trigger (json) : {trig_json}")
    print(f"  trigger (txt)  : {trig_txt}")
    print(f"  history (json) : {hist_json}")
    print(f"  trigger size   : {len(literals)} rare nets")
    print(f"  activation prob: ~{rareness:.3e}  (stealthy)")
    print(f"  payload output : {meta['payload_output']}")
    print(f"  elapsed        : {time.time()-t0:.1f}s")


# --------------------------------------------------------------------- #
def cmd_validate(args):
    orig = Circuit.from_file(args.orig)
    locked_text = open(args.locked).read()
    rec = json.load(open(args.trigger))
    literals = [(l["net"], int(l["rare_value"])) for l in rec["trigger_literals"]]
    act = rec.get("activating_input")
    act = np.array(act, dtype=np.uint8) if act is not None else None

    res = verify_payload(orig, locked_text, literals, rec["payload_output"],
                         n_patterns=args.patterns, activating_input=act)
    print("[ATTRITION] validation")
    print(f"  victim output             : {rec['payload_output']}")
    print(f"  random patterns tested     : {res['n_patterns']}")
    print(f"  trigger activations (rand) : {res['random_trigger_activations']} "
          f"(rate {res['random_trigger_rate']:.3e})")
    print(f"  equivalent when idle       : {res['equiv_when_inactive']}")
    print(f"  directed trigger satisfied : {res['directed_trigger_satisfied']}")
    print(f"  output flips when triggered: {res['directed_output_flips']}")
    ok = res["equiv_when_inactive"] and (res["directed_output_flips"] in (True, None))
    stealthy = res["random_trigger_rate"] == 0.0
    print(f"\n  VERDICT: {'VALID Trojan' if ok else 'INVALID'} | "
          f"{'STEALTHY (never fired under random test)' if stealthy else 'activated under random test'}")


# --------------------------------------------------------------------- #
def cmd_detect(args):
    circuit = Circuit.from_file(getattr(args, "in"))
    pool = _build_pool(args, circuit)
    T = args.trigger_size
    print(f"[ATTRITION] {getattr(args,'in')} {circuit} | rare nets={len(pool)} "
          f"| trigger size={T}")

    best, model, _ = train_ppo(pool, target_size=T, iterations=args.iters,
                               episodes_per_iter=args.episodes, hidden=args.hidden,
                               lr=args.lr, c_e=args.entropy, seed=args.seed,
                               verbose=False)

    detA = D.TestActivationDetector(circuit, n_tests=args.test_patterns, seed=123)
    detB = D.StructuralComboDetector(circuit, n_patterns=args.patterns,
                                     flag_fraction=args.flag_fraction,
                                     combo_budget=args.combo_budget)
    dets = {"TestActivation(cat.1)": detA, "StructuralCombo(cat.2)": detB}

    env = TriggerEnv(pool, target_size=T, seed=9)

    def attr_ht(rng):
        _, trig = _run_episode(env, model, rng)
        return [pool.literal(i) for i in trig], list(trig)

    def randcompat_ht(rng):
        trig = random_compatible_rollout(pool, T, rng)
        return [pool.literal(i) for i in trig], list(trig)

    def randrare_ht(rng):
        return D.random_rare_unconstrained(pool, T, rng)

    rows = []
    for name, fn in [("ATTRITION (PPO)", attr_ht),
                     ("random-compatible", randcompat_ht),
                     ("random-rare (paper baseline)", randrare_ht)]:
        succ, valid = D.attack_success_rate(circuit, fn, dets, pool=pool,
                                            n_trials=args.trials, seed=5)
        rows.append((name, valid, succ))

    print("\n[ATTRITION] attack success = Trojan is VALID (activatable) AND evades detector")
    print(f"{'method':30s} {'valid%':>7s} " +
          " ".join(f"{k:>22s}" for k in dets))
    for name, valid, succ in rows:
        print(f"{name:30s} {valid*100:6.1f}% " +
              " ".join(f"{succ[k]*100:21.1f}%" for k in dets))

    # headline multiplier vs. the random-rare baseline
    attr = rows[0][2]; base = rows[2][2]
    print("\n  attack-success multiplier (ATTRITION / random-rare baseline):")
    for k in dets:
        b = base[k]
        mult = ("inf" if b == 0 and attr[k] > 0 else f"{attr[k]/b:.1f}x" if b > 0 else "n/a")
        print(f"    {k:22s}: {mult}")


# --------------------------------------------------------------------- #
def _maybe_plot_history(history, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    fig, ax = plt.subplots(1, 2, figsize=(12, 4))
    ax[0].plot(history["iter"], history["mean_size"], label="mean trigger size")
    ax[0].plot(history["iter"], history["max_size"], label="max trigger size")
    ax[0].set_xlabel("PPO iteration"); ax[0].set_ylabel("compatible rare nets")
    ax[0].set_title("Trigger growth (RL search)"); ax[0].legend(); ax[0].grid(alpha=.3)
    ax[1].plot(history["iter"], history["entropy"], color="tab:red")
    ax[1].set_xlabel("PPO iteration"); ax[1].set_ylabel("policy entropy")
    ax[1].set_title("Policy entropy (exploration -> exploitation)"); ax[1].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(path, dpi=110); plt.close(fig)
    print(f"  history plot   : {path}")


# --------------------------------------------------------------------- #
def build_parser():
    p = argparse.ArgumentParser(description="ATTRITION (RL HT insertion) - LockForge-style reproduction")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--theta", type=float, default=0.05, help="rareness threshold")
        sp.add_argument("--patterns", type=int, default=8000, help="random patterns for probabilities")
        sp.add_argument("--trigger-size", type=int, default=12, dest="trigger_size")
        sp.add_argument("--iters", type=int, default=40, help="PPO iterations")
        sp.add_argument("--episodes", type=int, default=20, help="episodes per PPO iteration")
        sp.add_argument("--hidden", type=int, default=64)
        sp.add_argument("--lr", type=float, default=3e-3)
        sp.add_argument("--entropy", type=float, default=0.02, help="entropy bonus coeff")
        sp.add_argument("--max-nets", type=int, default=None, dest="max_nets",
                        help="cap rare-net pool (keep rarest N)")
        sp.add_argument("--seed", type=int, default=42)

    sp = sub.add_parser("insert", help="find trigger with PPO and insert Trojan")
    sp.add_argument("--in", required=True, help="input .bench netlist")
    sp.add_argument("--out", required=True, help="output locked/HT .bench")
    sp.add_argument("--payload-output", default=None, dest="payload_output")
    common(sp); sp.set_defaults(func=cmd_insert)

    sp = sub.add_parser("validate", help="verify an inserted Trojan")
    sp.add_argument("--orig", required=True)
    sp.add_argument("--locked", required=True)
    sp.add_argument("--trigger", required=True, help="the *_trigger.json file")
    sp.add_argument("--patterns", type=int, default=20000)
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("detect", help="run detectors + attack-success comparison")
    sp.add_argument("--in", required=True)
    sp.add_argument("--trials", type=int, default=60)
    sp.add_argument("--test-patterns", type=int, default=20000, dest="test_patterns")
    sp.add_argument("--flag-fraction", type=float, default=0.15, dest="flag_fraction")
    sp.add_argument("--combo-budget", type=float, default=1e7, dest="combo_budget")
    common(sp); sp.set_defaults(func=cmd_detect)
    return p


def main():
    args = build_parser().parse_args()
    # argparse stores --combo-budget as float; keep it numeric
    if hasattr(args, "combo_budget"):
        args.combo_budget = int(args.combo_budget)
    args.func(args)


if __name__ == "__main__":
    main()
