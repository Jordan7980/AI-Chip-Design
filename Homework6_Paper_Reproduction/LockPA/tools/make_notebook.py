#!/usr/bin/env python3
"""Build LockPA_Demo.ipynb (same structure as the LockForge educational demo,
but every cell runs the real implementation instead of a simulation)."""
import nbformat as nbf

nb = nbf.v4.new_notebook()
C = []


def md(s):
    C.append(nbf.v4.new_markdown_cell(s.strip()))


def code(s):
    C.append(nbf.v4.new_code_cell(s.strip()))


md("""
# LockPA: Logic Locking With Provable Security Against Power Analysis Attacks
## Reproduction for the LLM4ChipDesign course (LockForge workflow)

**Paper:** A. Sengupta, B. Mazumdar, M. Yasin, O. Sinanoglu, *Logic Locking With Provable
Security Against Power Analysis Attacks*, IEEE TCAD 39(4):766-778, 2020.

### The question the paper asks
Logic locking hides a design's function behind a secret key stored in tamper-proof memory.
Breaking into that memory is hard, but **power side channels are not**: an attacker who buys an
activated chip can apply inputs, measure its power, and run **Differential Power Analysis (DPA)**
to recover the key.

### What we reproduce
| Step | Paper's methodology | Here |
|---|---|---|
| 1 | Lock ISCAS-85 circuits with traditional schemes (RLL, FLL) and SAT-resilient schemes (SARLock, SFLL-HD) | `lockpa/locking.py` |
| 2 | Simulate the activated chip's switching power on chosen inputs | `lockpa/power.py` |
| 3 | DPA with **mutual-information analysis (MIA)**, divide-and-conquer per key bit | `lockpa/attack.py` |
| 4 | Show RLL/FLL leak key bits; SAT-resilient locking does not | E2-E4 |
| 5 | Provable link: SAT-attack resilience implies DPA resilience (MI bound) | `lockpa/metrics.py`, E5 |
""")

md("## 🔧 Environment Setup")
code("""
import os, sys, subprocess
try:
    import google.colab
    IN_COLAB = True
except ImportError:
    IN_COLAB = False

if IN_COLAB:
    # Replace with your own repository URL
    subprocess.run(["git", "clone", "https://github.com/<your-username>/LockPA.git"])
    os.chdir("LockPA")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "numpy", "pandas", "matplotlib"])

# When run from the repo's root folder, everything is local
if os.path.basename(os.getcwd()) != "LockPA" and os.path.isdir("LockPA"):
    os.chdir("LockPA")
sys.path.insert(0, os.getcwd())

import numpy as np, pandas as pd, matplotlib.pyplot as plt
from lockpa.bench import read_bench, outputs, random_patterns, key_to_str
from lockpa.locking import lock
from lockpa.power import acquire_traces
from lockpa.attack import dpa_attack, key_recovery_rate, mutual_information
from lockpa.metrics import validate, empirical_epsilon, analytic_epsilon, traces_needed
print("LockPA loaded from", os.getcwd())
""")

md("""
## 📁 Benchmark circuits
Real ISCAS-85 netlists (converted from gate-level Verilog with `tools/verilog2bench.py`).
""")
code("""
benches = ["c17", "c432", "c499", "c880", "c1355", "c1908"]
pd.DataFrame({b: read_bench(f"benchmarks/{b}.bench").stats() for b in benches}).T
""")

md("""
## 🔐 Step 1 - Lock the circuit with four schemes
* **RLL**: XOR/XNOR key gates on random nets (key bit 0 -> XOR, 1 -> XNOR).
* **FLL**: key gates on the nets with the highest *fault impact* `NoP0*NoO0 + NoP1*NoO1`.
* **SARLock**: `Y xor ([X == K] and [K != K*])`, a point function.
* **SFLL-HD(h)**: strip the function for inputs with `HD(X, K*) = h` and restore it with
  `[HD(X, K) = h]`.

**How to think about it:** RLL and FLL make *every* wrong key corrupt many outputs (high corruption).
SARLock and SFLL make a wrong key corrupt only a tiny set of inputs. That is what defeats the SAT attack,
and, as the paper argues, the DPA attack too.
""")
code("""
c = read_bench("benchmarks/c432.bench")
locked = {}
rows = []
for s in ["rll", "fll", "sarlock", "sfll-hd"]:
    L, key = lock(c, s, 32, seed=0, h=2)
    locked[s] = (L, key)
    v = validate(c, L, key)
    rows.append(dict(scheme=s, key_bits=len(key), gates=len(L.gates),
                     overhead_pct=round(100*(len(L.gates)-len(c.gates))/len(c.gates), 1), **v))
pd.DataFrame(rows)
""")

md("""
## ⚡ Step 2 - Measure power on the activated chip
Each clock cycle's dynamic power is modelled as the capacitance-weighted number of toggling nets
(Hamming-distance model), plus Gaussian noise.
""")
code("""
L, key = locked["rll"]
rng = np.random.default_rng(1)
pats, traces, snr = acquire_traces(L, key, 2000, 0.5, rng)
plt.figure(figsize=(9, 3))
plt.plot(traces[:200], color="#257de0", lw=1.5)
plt.title("RLL-locked c432: simulated power, first 200 cycles", loc="left")
plt.xlabel("clock cycle"); plt.ylabel("switching power (a.u.)"); plt.grid(alpha=.3)
plt.show()
print(f"SNR of total power: {snr:.1f}")
""")

md("""
## 🕵️ Step 3 - DPA with mutual-information analysis
For key bit *i* and hypothesis *b*, the attacker simulates the locked netlist, predicts the switching
in the fan-out of key input *i*, and scores the prediction with **I(P ; L_b)**. Bits that are still
unknown are averaged over random values in the first pass. Later passes use the current best guess.
""")
code("""
res = []
for s, (L, key) in locked.items():
    pats, tr, _ = acquire_traces(L, key, 2000, 0.0, np.random.default_rng(7))
    for model in (["tfo", "functional"] if s in ("sarlock", "sfll-hd") else ["tfo"]):
        r = dpa_attack(L, pats, tr, distinguisher="mia", model=model, seed=0)
        res.append(dict(scheme=s, leakage_model=model, key_recovery=key_recovery_rate(r["key"], key)))
pd.DataFrame(res)
""")

md("""
## 📐 Step 4 - The provable bound
Let **eps** be the fraction of inputs for which flipping a key bit changes the circuit's functional
values. In every other cycle both hypotheses predict *identical* power, so

  I(K_i ; P | X) <= 2·eps bits per trace  ⇒  N >= 1/(2·eps) traces per key bit.

The SAT attack needs ~1/eps iterations, so **low eps gives SAT resilience and DPA resilience together**.
""")
code("""
rows = []
for s, (L, key) in locked.items():
    emp = np.median(empirical_epsilon(L, key, 5000))
    eps = analytic_epsilon(s, len(key), 2 if s == "sfll-hd" else 0) if s in ("sarlock", "sfll-hd") else emp
    rows.append(dict(scheme=s, eps=eps, traces_needed_per_bit=traces_needed(eps)))
pd.DataFrame(rows)
""")

md("## 📊 Full reproduction results (from `python LockPA.py experiment --preset full`)")
code("""
from IPython.display import Image, display
for f in ["fig_krr_vs_traces.png", "fig_krr_vs_noise.png", "fig_traces_needed.png"]:
    p = os.path.join("results", f)
    if os.path.exists(p):
        display(Image(p))
e2 = pd.read_csv("results/E2_krr_vs_traces.csv")
e2.groupby(["model", "scheme", "traces"]).krr.mean().unstack().round(2)
""")

md("""
## 🎯 Running LockPA from the command line (LockForge style)
```bash
python LockPA.py lock --in benchmarks/c880.bench --out c880_rll.bench --scheme rll --k 32 --seed 42
python LockPA.py validate --orig benchmarks/c880.bench --locked c880_rll.bench --key-file c880_rll.key
python LockPA.py traces --locked c880_rll.bench --key-file c880_rll.key --n 2000 --noise 0.5 --out tr.npz
python LockPA.py attack --locked c880_rll.bench --traces tr.npz --key-file c880_rll.key --dist mia
python LockPA.py bound --locked c880_rll.bench --key-file c880_rll.key --scheme rll
python LockPA.py experiment --preset full
```

## 📚 Takeaways
1. Traditional locking (RLL) leaks key bits to DPA because each key gate changes the circuit's
   switching on a large fraction of inputs.
2. FLL's clustered key gates create **aliasing**: only XORs of key bits are identifiable, so DPA
   stays near guessing per bit. That is not real security: the SAT attack still breaks FLL.
3. SAT-resilient point-function locking has eps ≈ 2^-k, which needs over 10^6 traces per key bit under the
   paper's functional leakage model, and our MIA attack stays at chance.
4. **Caveat found in this reproduction:** if the attacker also models switching *inside* the
   key-comparison (restore) unit, SFLL-HD/SARLock leak again. The provable guarantee covers the key's
   functional effect, not the switching of the comparator's own gates. See README §Discussion.
""")

nb["cells"] = C
nb["metadata"]["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
nbf.write(nb, "LockPA_Demo.ipynb")
print("wrote LockPA_Demo.ipynb")
