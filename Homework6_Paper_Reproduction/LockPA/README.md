# LockPA: Logic Locking With Provable Security Against Power Analysis Attacks (reproduction)

Reproduction of

> A. Sengupta, B. Mazumdar, M. Yasin, O. Sinanoglu,
> **"Logic Locking With Provable Security Against Power Analysis Attacks,"**
> *IEEE Trans. CAD* 39(4):766–778, 2020. DOI: 10.1109/TCAD.2019.2897699

built with AI agents following the **LockForge** workflow (stand-alone Python tool with
`lock` / `validate` sub-commands on ISCAS `.bench` netlists, plus a demo notebook).
CPU only, pure Python + NumPy.

---

## 1. The paper in one paragraph

Logic locking adds key-controlled gates to a design; the key is loaded into tamper-proof
memory after fabrication. An attacker who buys an **activated** chip cannot read that
memory, but can apply inputs and measure **power**. The paper:

1. mounts a **differential power analysis (DPA)** attack using **mutual-information analysis
   (MIA)** on locked netlists, recovering key bits one at a time;
2. shows that *traditional* locking (**RLL**, **FLL**) leaks a large share of key bits;
3. proves that *SAT-attack-resilient* locking (point-function schemes such as **SARLock** and
   **SFLL-HD**) is also **provably** resilient against this DPA, and confirms it experimentally.

## 2. What is implemented

| File | Content |
|---|---|
| `lockpa/bench.py` | `.bench` parser/writer, NumPy bit-parallel logic simulator |
| `lockpa/locking.py` | **RLL** (random XOR/XNOR), **FLL** (fault-impact `NoP0·NoO0+NoP1·NoO1`), **SARLock**, **SFLL-HD(h)** (gate-level popcount + comparator) |
| `lockpa/power.py` | toggle-count (Hamming-distance) power model, capacitance = 1 + fan-out, Gaussian noise |
| `lockpa/attack.py` | per-key-bit DPA: MIA (default) and CPA distinguishers, marginalisation over unknown bits, iterative refinement, leakage-model options |
| `lockpa/metrics.py` | functional validation, ε (input fraction a key bit sensitises), MI bound, traces-needed bound |
| `lockpa/experiments.py` | experiments E1–E6, CSVs and figures |
| `LockPA.py` | LockForge-style CLI |
| `LockPA_Demo.ipynb` | executed walkthrough notebook (Colab-ready) |
| `tools/verilog2bench.py` | Verilog→bench converter used to create `benchmarks/` |
| `docs/AGENT_LOG.md` | prompts, errors and refinements of the agent session |

### Attack (how to think about it)

For key bit *i* and hypothesis *b ∈ {0,1}*, the attacker:

1. simulates the locked netlist on the same inputs that were applied to the chip;
2. predicts the switching power of the nets in the fan-out of key input *i*. Other key bits are
   unknown, so in the first pass they are averaged over random values; later passes use the
   current best guess;
3. computes `I(P ; L_b)` (MIA) between measured and predicted power, and keeps the better *b*.

Note: the key gate `y = x ⊕ k` toggles exactly when `x` toggles, whatever `k` is. The key
only becomes visible in the power **downstream**, where `y` meets other signals. That is
why the prediction uses the whole fan-out cone.

### Provable part (our reconstruction of the SAT ⇒ DPA argument)

Let **ε** = Pr<sub>x</sub>[flipping key bit *i* changes a primary output]. For a point-function
scheme the key reaches the design only through the flip signal on the protected output. In any cycle
where neither the previous nor the current input is sensitised, both hypotheses predict *identical*
switching of the functional logic, so

```
I(K_i ; P_t | X) ≤ 2ε  bits per trace     ⇒     N ≥ 1 / (2ε)  traces per key bit
```

The SAT attack needs ~1/ε iterations, so **the same small ε gives SAT resilience and DPA resilience**.
For SARLock ε = 2<sup>-k</sup>; for SFLL-HD<sup>h</sup> ε = 2·C(k,h)/2<sup>k</sup>.

## 3. How to run

```bash
pip install -r requirements.txt
```

```bash
python LockPA.py lock --in benchmarks/c880.bench --out c880_rll.bench --scheme rll --k 32 --seed 42
```

```bash
python LockPA.py validate --orig benchmarks/c880.bench --locked c880_rll.bench --key-file c880_rll.key
```

```bash
python LockPA.py traces --locked c880_rll.bench --key-file c880_rll.key --n 2000 --noise 0.5 --out tr.npz
```

```bash
python LockPA.py attack --locked c880_rll.bench --traces tr.npz --key-file c880_rll.key --dist mia
```

```bash
python LockPA.py bound --locked c880_rll.bench --key-file c880_rll.key --scheme rll
```

Every experiment and figure (about 5 min on 4 CPU cores; `--preset quick` is about 1 min):

```bash
python LockPA.py experiment --preset full --workers 4
```

Options: `--scheme rll|fll|sarlock|sfll-hd`, `--h` (SFLL Hamming distance), `--dist mia|cpa`,
`--model tfo|functional`, `--depth` (local DPA window), `--noise` (noise std / signal std).

## 4. Results (k = 32, ISCAS-85, averaged over 4 lock seeds)

### E1 – Functional validation and overhead (`results/E1_validation.csv`)
All 20 locked circuits (5 benchmarks × 4 schemes) are **equivalent to the original with the correct
key** (4096 random patterns). Wrong-key output error rate: RLL 0.94–1.0, FLL 0.93–1.0, SARLock and
SFLL-HD 0.0 (point functions corrupt ~2<sup>-k</sup> of inputs).

### E2 – DPA (MIA) key-recovery rate vs. traces (`fig_krr_vs_traces.png`)

| leakage model | scheme | 250 | 500 | 1000 | 2000 | 4000 |
|---|---|---|---|---|---|---|
| full fan-out | **RLL** | 0.65 | 0.71 | 0.74 | 0.73 | **0.76** |
| full fan-out | **FLL** | 0.49 | 0.48 | 0.49 | 0.45 | 0.45 |
| full fan-out | SARLock | 0.55 | 0.57 | 0.60 | 0.68 | 0.74 |
| full fan-out | SFLL-HD(2) | 0.51 | 0.53 | 0.64 | 0.69 | 0.78 |
| **functional** (paper's model) | **SARLock** | 0.53 | 0.53 | 0.53 | 0.53 | **0.53** |
| **functional** (paper's model) | **SFLL-HD(2)** | 0.53 | 0.54 | 0.54 | 0.54 | **0.54** |

![](results/fig_krr_vs_traces.png)

### E3 – Noise (c880, 2000 traces) (`fig_krr_vs_noise.png`)
RLL stays at 0.74–0.75 up to noise = 2× signal and drops to 0.68 at 4×. The comparator leakage of
SFLL-HD disappears at noise ≥ 1× (0.48–0.55).

### E4 – Key size (c880, RLL): 16 bit 0.75 · 32 bit 0.75 · 64 bit 0.68.

### E5 – Provable bound (`fig_traces_needed.png`)

| scheme | ε | traces needed per key bit | SAT iterations ≈ 1/ε |
|---|---|---|---|
| RLL | 0.18 – 0.38 (simulated) | ~1–3 | ~3–6 |
| FLL | 0.91 – 1.0 (simulated) | ~1 | ~1 |
| SARLock | 2.3·10⁻¹⁰ | **2.1·10⁹** | 4.3·10⁹ |
| SFLL-HD(h=2) | 2.3·10⁻⁷ | **2.2·10⁶** | 4.3·10⁶ |

### E6 – Distinguisher (c432, 2000 traces, MIA / CPA): RLL 0.63 / 0.63, FLL 0.42 / 0.42, SARLock 0.70 / 0.62, SFLL-HD 0.76 / 0.67. MIA matches CPA on RLL/FLL and is stronger on the comparator leakage.

## 5. Comparison with the paper and discussion

| Paper claim | Reproduced? |
|---|---|
| DPA/MIA recovers a large share of RLL key bits | ✅ 59–85% depending on circuit and trace count, 76% on average at 4000 traces (secondary sources quote ~60% for 32-bit keys) |
| Longer keys reduce the per-bit success | ✅ 0.75 → 0.68 for 32 → 64 bits (sources quote ~45% for 64-bit) |
| FLL produces key aliasing ("ghost keys") | ✅ FLL places key gates back-to-back on high-impact nets, so only XORs of key bits are identifiable, and per-bit recovery stays ≈ 0.45–0.5 |
| SAT-resilient locking resists DPA, provably | ✅ under the **functional** leakage model: 0.53 (chance) at every trace count, and the bound requires ≥ 10⁶ traces |
| | ⚠️ **not** when the attacker also models switching *inside the comparator / restore unit* (0.74–0.78 at 4000 noiseless traces) |

**Why the ⚠️ happens.** The restore unit computes `[HD(X, K) = h]` from `x_i ⊕ k_i`. Its
internal AND/OR/adder gates switch differently for `k_i = 0` and `k_i = 1`, even though the unit's
*output* is almost always 0. The provable argument bounds the leakage through the key's
**functional effect**; it does not cover the comparator's own gates. In our model this extra
leakage is weak (it is gone once noise ≥ the signal level) but real. This agrees with later work
that reports power attacks on post-SAT schemes (e.g. the 2024 ETS paper on DPA against post-SAT
locking). A balanced or masked comparator would be needed to close it.

**Limitations.** Power is a toggle-count simulation, not SPICE. SFLL's perturb unit is not resynthesised, so its area
overhead (88–266%) is overstated. FLL inserts 8 gates per fault-impact recomputation. **The paper PDF could not be
downloaded from the sandbox**, so the methodology follows secondary descriptions, and the bound in
§2 is our own derivation. See `docs/AGENT_LOG.md`.

## 6. Benchmarks
`benchmarks/*.bench` are the ISCAS-85 circuits c17, c432, c499, c880, c1355 and c1908, converted from the
gate-level Verilog that ships with the `circuitgraph` PyPI package.
