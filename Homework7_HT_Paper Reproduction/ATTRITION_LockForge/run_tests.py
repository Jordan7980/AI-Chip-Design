#!/usr/bin/env python3
"""
run_tests.py -- fast self-checks for the ATTRITION reproduction.

Run:  python run_tests.py
These are lightweight correctness checks (seconds), not a full benchmark.
"""
import numpy as np

from attrition.bench import Circuit, random_patterns
from attrition.rareness import build_rare_pool
from attrition.env import TriggerEnv
from attrition.ppo import ActorCritic
from attrition.trojan import insert_trojan, verify_payload

PASS, FAIL = "PASS", "FAIL"


def check(name, cond):
    print(f"  [{PASS if cond else FAIL}] {name}")
    return bool(cond)


def test_simulator():
    print("test: BENCH parser + simulator")
    c = Circuit.from_file("benchmarks/c432.bench")
    ok = check("I/O counts (c432 = 36 in / 7 out)",
               len(c.inputs) == 36 and len(c.outputs) == 7)
    X = random_patterns(2000, len(c.inputs), np.random.default_rng(0))
    v1 = c.simulate(X); v2 = c.simulate(X)
    ok &= check("deterministic", all(np.array_equal(v1[n], v2[n]) for n in c.nets))
    ok &= check("output probabilities in (0,1)",
                all(0.0 < v1[o].mean() < 1.0 for o in c.outputs))
    return ok


def test_grad():
    print("test: PPO gradient check (finite differences)")
    rng = np.random.default_rng(0)
    O, A, B = 7, 5, 11
    m = ActorCritic(O, A, hidden=6, seed=1)
    batch = dict(obs=rng.standard_normal((B, O)), act=rng.integers(0, A, B),
                 mask=rng.random((B, A)) > 0.3, old_logp=rng.standard_normal(B) * 0.1,
                 adv=rng.standard_normal(B), ret=rng.standard_normal(B))
    for i in range(B):
        if not batch["mask"][i].any():
            batch["mask"][i, 0] = True
        if not batch["mask"][i, batch["act"][i]]:
            batch["act"][i] = np.where(batch["mask"][i])[0][0]
    _, grads, _ = m.loss_and_grads(batch)
    eps, maxerr = 1e-6, 0.0
    for p in m.params:
        W = getattr(m, p); flat = W.ravel(); gf = np.asarray(grads[p]).ravel()
        for k in rng.choice(flat.size, size=min(6, flat.size), replace=False):
            o = flat[k]
            flat[k] = o + eps; lp, _, _ = m.loss_and_grads(batch)
            flat[k] = o - eps; lm, _, _ = m.loss_and_grads(batch)
            flat[k] = o
            num = (lp - lm) / (2 * eps)
            maxerr = max(maxerr, abs(num - gf[k]) / (abs(num) + abs(gf[k]) + 1e-9))
    return check(f"max relative grad error {maxerr:.1e} < 1e-4", maxerr < 1e-4)


def test_compatibility_and_trojan():
    print("test: rare nets, compatibility, Trojan insertion + payload")
    c = Circuit.from_file("benchmarks/c3540.bench")
    pool = build_rare_pool(c, theta=0.05, n_patterns=6000, seed=42)
    ok = check("found rare nets", len(pool) > 0)

    # grow a compatible trigger greedily (fast, no training needed for the test)
    env = TriggerEnv(pool, target_size=8, seed=0)
    trig = env.greedy_rollout()
    ok &= check("greedy trigger is compatible", pool.is_compatible(trig))

    lits = [pool.literal(i) for i in trig]
    text, meta = insert_trojan(c, lits)
    ok &= check("locked netlist re-parses", Circuit.from_text(text) is not None)

    act = pool.activating_input(trig)
    res = verify_payload(c, text, lits, meta["payload_output"],
                         n_patterns=10000, activating_input=act)
    ok &= check("equivalent to original when idle", res["equiv_when_inactive"])
    ok &= check("payload flips output on trigger", res["directed_output_flips"] is True)
    return ok


def main():
    results = [test_simulator(), test_grad(), test_compatibility_and_trojan()]
    print("\n" + ("ALL TESTS PASSED" if all(results) else "SOME TESTS FAILED"))
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
