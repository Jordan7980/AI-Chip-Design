# ATTRITION — LockForge-style reproduction

A faithful, **CPU-only, pure-Python** reproduction of

> **ATTRITION: Attacking Static Hardware Trojan Detection Techniques Using
> Reinforcement Learning.**
> Vasudev Gohil, Hao Guo, Satwik Patnaik, Jeyavijayan Rajendran.
> *ACM CCS 2022*, pp. 1275–1289.
> Paper: https://dl.acm.org/doi/10.1145/3548606.3560690 ·
> Preprint: https://arxiv.org/abs/2208.12897 ·
> Authors' material: https://github.com/gohil-vasudev/ATTRITION

Built to match the **LockForge** teaching workflow: a single self-contained
tool that reads a `.bench` gate-level netlist, applies its technique, and
emits the transformed netlist **plus** a key/trigger file and a history JSON,
with a separate validation step — no GPU, no proprietary tooling.

> ⚠️ **Scope / ethics.** ATTRITION is a *defensive evaluation* paper: it
> stress-tests **static hardware-Trojan detectors** to expose their blind
> spots so better detectors can be built. This reproduction operates only on
> public ISCAS benchmark netlists in simulation. It inserts a benchmark
> Trojan into a *file* to measure how well detectors catch it. It is a
> detector-evaluation harness, not a tool against any real device.

---

## 1. What ATTRITION does (and what this code reproduces)

Static HT detectors assume a Trojan hides behind a **rare trigger** — a
condition that is almost never satisfied during normal operation — and so
they hunt for **rare nets** (nets that take a value only very seldom) as
likely trigger sites.

ATTRITION's insight: assemble a trigger from a **large set of *mutually
compatible* rare nets**. "Compatible" means there exists at least one input
pattern that drives all of them to their rare value simultaneously (so the
Trojan *can* fire). Such a trigger is:

* **stealthy** — its activation probability is the product of many rare
  events, i.e. astronomically small → a finite test set never activates it;
* **evasive** — spread across so many nets that a structural detector's
  bounded combination search can never reconstruct the exact trigger.

Finding a *large* mutually-compatible set is a hard combinatorial search.
ATTRITION casts it as a **Markov Decision Process** and solves it with
**Proximal Policy Optimization (PPO)**. This repo reproduces that pipeline:

| Paper concept | This repo |
|---|---|
| Rare-net identification via functional simulation + threshold θ | `attrition/rareness.py` |
| MDP: start from a rare net, add compatible rare nets; reward ∝ size of the compatible trigger | `attrition/env.py` |
| PPO agent | `attrition/ppo.py` (pure NumPy, gradient-checked), driven by `attrition/train.py` |
| Trigger = AND of rare-net literals; XOR payload | `attrition/trojan.py` |
| Two categories of static detectors + "attack success vs random HT" | `attrition/detectors.py` |

### Reproduced results (default settings, `c3540`)

* **PPO learns the search.** Mean trigger size climbs over training and the
  policy reaches the compatibility ceiling far more reliably than random
  selection — e.g. at an ambitious target it reaches large compatible
  triggers **~5×** more often than random-compatible selection.
* **The Trojan is a real, stealthy Trojan.** `validate` shows it is
  functionally identical to the original when idle, **flips** the victim
  output under a directed activating pattern, and **never fires** across
  20 000 random test patterns.
* **It evades both detector categories.** ATTRITION Trojans are ~100 %
  *valid* and evade the test-activation and structural detectors, whereas the
  paper's **random-rare baseline is ~0 % valid** (uniformly random rare-net
  sets are almost always *incompatible* → dead Trojans). This mirrors the
  paper's headline that ATTRITION's attack-success rate is orders of
  magnitude above randomly-inserted HTs.

---

## 2. Quick start

```bash
pip install -r requirements.txt

# (one-time) generate open-source ISCAS .bench benchmarks
python benchmarks/prepare_benchmarks.py

# 1) INSERT: search for an evasive trigger with PPO and splice the Trojan
python ATTRITION.py insert --in benchmarks/c3540.bench \
    --out outputs/c3540_ht.bench --trigger-size 12 --theta 0.05 \
    --iters 40 --seed 42

# 2) VALIDATE: prove the Trojan is correct and stealthy
python ATTRITION.py validate --orig benchmarks/c3540.bench \
    --locked outputs/c3540_ht.bench --trigger outputs/c3540_ht_trigger.json

# 3) DETECT: run both detector categories + attack-success comparison
python ATTRITION.py detect --in benchmarks/c3540.bench \
    --trigger-size 12 --theta 0.05 --iters 40 --seed 42
```

`insert` writes, LockForge-style:
`*_ht.bench` (locked netlist), `*_trigger.json` / `*_trigger.txt` (the
"key"/trigger spec), `*_history.json`, and `*_history.png`.

A guided walk-through is in **`demo.ipynb`**.

---

## 3. Bottlenecks encountered & replacement strategies

Per the assignment ("replace proprietary benchmarks/PDKs/unavailable data
with open-source alternatives; keep it modular so the original can be plugged
in; document your strategy"):

| # | Bottleneck | Replacement strategy | Modularity (plug the original back in) |
|---|---|---|---|
| **1** | **Benchmarks.** The paper uses ISCAS-85/89 and larger designs; the canonical ISCAS `.bench` distribution is not openly hosted and the authors' repo ships only a few HT-infested designs. | Use the **`circuitgraph`** PyPI package, which bundles ISCAS-85/89/EPFL netlists as generic-gate Verilog, and convert to `.bench` (`benchmarks/prepare_benchmarks.py`). | Every tool reads `.bench` directly. Drop the *original* ISCAS/your own `.bench` files into `benchmarks/` and nothing else changes. |
| **2** | **No GPU / no DL framework.** The paper trains PPO (typically with a GPU DL stack). The assignment says no advanced GPUs. | PPO re-implemented in **pure NumPy** (`ppo.py`): small actor-critic MLP, GAE, clipped objective, Adam. Backprop is **finite-difference gradient-checked**. The MDP is tiny, so CPU is plenty (a full run is seconds–tens of seconds). | `ppo.py`/`train.py` are isolated. Swap in PyTorch by replacing `ActorCritic`+`train_ppo` with the same `(obs, action-mask)→(logits, value)` contract; `env.py` is framework-agnostic. |
| **3** | **Exact compatibility (SAT).** Deciding whether a rare-net set can be simultaneously satisfied is, in general, a SAT query; a bundled industrial SAT setup is out of scope here. | **Simulation-based compatibility**: a set is compatible iff its rare-value activation masks share ≥1 sampled pattern (bitwise-AND over the stimulus). Standard, accurate for rare-net conjunctions, and fast. | `RareNetPool.is_compatible/can_add` are the only touch points. Replace them with a PySAT/Z3 call on the trigger's logic cone for exact answers; the env/agent are unchanged. |
| **4** | **The 8 detection techniques.** The paper evades 8 techniques across 2 categories; most rely on original (often non-public) implementations. | Model **one faithful representative per category** and measure evasion exactly as the paper does (attack success vs. random HTs): **(1) test/activation-based** (`TestActivationDetector`, in the spirit of rare-net test generation à la MERO) and **(2) structural/functional-analysis** (`StructuralComboDetector`, using signal rareness + **SCOAP** controllability and a bounded combination budget). | `detectors.py` exposes a uniform `detects(literals)->bool` interface. Add any real detector (ML model, FANCI/VeriTrust-style analysis, a vendor tool wrapper) by implementing that one method; `attack_success_rate` consumes it as-is. |
| **5** | **Sequential circuits / flip-flops.** ATTRITION also handles sequential designs; full sequential justification needs time-frame expansion. | Restrict to **combinational** analysis (ISCAS-85 and combinational cones). DFFs are parsed and treated as boundaries so sequential `.bench` still loads. | `bench.py` already parses `DFF`; add time-frame unrolling there to extend to full sequential analysis without touching the RL/detector code. |

### Category → technique mapping (what detector stands in for what)

* **Category 1 — test/activation-based** (our `TestActivationDetector`):
  stands in for rare-net **test-pattern generation** detectors (e.g.
  MERO-style N-detect and relatives). Evaded because a huge compatible
  rare-net conjunction is essentially never activated by a finite test set.
* **Category 2 — structural / functional analysis** (our
  `StructuralComboDetector`): stands in for **net-feature / testability**
  detectors (signal probability, SCOAP controllability, and classifiers
  built on them). Evaded because flagging rare nets is easy but confirming
  *which* large combination is the trigger explodes combinatorially.

---

## 4. How the pieces fit

```
benchmarks/prepare_benchmarks.py   ISCAS Verilog ──► .bench            (substitute data)
attrition/bench.py                 parse + vectorized logic simulation
attrition/rareness.py              signal probs ► rare nets ► activation masks ► compatibility
attrition/env.py                   MDP: grow a compatible rare-net trigger
attrition/ppo.py                   pure-NumPy PPO (actor-critic, GAE, clip, Adam)
attrition/train.py                 PPO training loop ► best trigger + history
attrition/trojan.py                AND-tree trigger + XOR payload ► locked .bench ; verify
attrition/detectors.py             2 detector categories + attack-success metric
ATTRITION.py                       CLI: insert / validate / detect
demo.ipynb                         LockForge-style guided demo
```

## 5. Key parameters

| Flag | Meaning | Default |
|---|---|---|
| `--theta` | rareness threshold (net is rare if `min(P0,P1) < θ`) | 0.05 |
| `--patterns` | random patterns for probability/compatibility estimation | 8000 |
| `--trigger-size` | target number of rare nets in the trigger | 12 |
| `--iters` / `--episodes` | PPO iterations / episodes per iteration | 40 / 20 |
| `--lr` / `--hidden` / `--entropy` | PPO learning rate / MLP width / entropy bonus | 3e-3 / 64 / 0.02 |
| `--flag-fraction` / `--combo-budget` | structural detector: fraction flagged / combos it can check | 0.15 / 1e7 |

## 6. Tests / sanity checks baked in

* **PPO gradient check** vs. finite differences (`max rel. error ~1e-7`).
* **Simulator determinism** and correct ISCAS I/O counts.
* **Payload correctness**: equivalence when idle + directed output flip.
* **Stealth**: trigger activation rate over random test patterns.
