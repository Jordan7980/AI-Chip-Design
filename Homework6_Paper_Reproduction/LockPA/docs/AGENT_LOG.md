# Agent interaction log

This reproduction was built with an AI coding agent (Claude Code, running in a cloud
sandbox). This file records the prompts, the errors the agent hit and the refinements it
made, in order. It is part of the assignment's "documentation of agent interactions".

## 0. Prompt

> *"Reproduce the paper 'Logic Locking With Provable Security Against Power Analysis Attacks'
> following the LockForge workflow that I have given you."*
> Spreadsheet instruction: *"Follow the LockForge workflow to produce the implementations
> (Python preferred) of the following Logic Locking related papers. No need of advanced GPUs."*
> Attached: `LockForge_Educational_Demo.ipynb` (the reference workflow).

What the agent took from the LockForge notebook:
- each technique is a stand-alone Python script with a `lock` sub-command and a
  `simulate`/`validate` sub-command, working on ISCAS `.bench` netlists;
- a demo notebook walks through setup → benchmark → technique → validation → comparison;
- *the notebook's own cells only simulate results* (random numbers). The assignment says
  "simply running code is insufficient", so here every number comes from real simulation.

## 1. Getting the paper (error → workaround)

| Attempt | Result |
|---|---|
| Web search for the title | ✅ bibliographic data: Sengupta, Mazumdar, Yasin, Sinanoglu, IEEE TCAD 39(4) 2020, DOI 10.1109/TCAD.2019.2897699 |
| Fetch IEEE Xplore / AMiner / Bohrium pages | ❌ `getaddrinfo ENOTFOUND`: the sandbox's network only allows package registries |
| `curl` arXiv / Semantic Scholar / Crossref APIs | ❌ blocked (HTTP 000) |
| Further web searches | ✅ secondary sources: the paper runs DPA with **mutual-information analysis** against RLL / FLL; reported ~60% of key bits recovered for 32-bit keys (~45% for 64-bit) with "ghost keys" from aliasing; DPA fails on SFLL-HD; the paper formally links **SAT-attack resilience to DPA resilience** |

**Consequence:** the PDF was never read. The implementation follows the methodology as
described by those sources. The provable bound in `lockpa/metrics.py` is the agent's own
derivation of that SAT⇒DPA argument and is labelled as such. **Before submitting, check
the formulas and numbers against your copy of the paper.**

## 2. Benchmarks (error → workaround)

- ISCAS-85 `.bench` files could not be downloaded (GitHub blocked).
- PyPI *was* reachable. The `circuitgraph` wheel ships the ISCAS-85 netlists as primitive-gate
  Verilog → the agent wrote `tools/verilog2bench.py` and converted c17, c432, c499, c880,
  c1355, c1908. Sanity check: the gate and I/O counts match the known benchmark sizes (c432: 36 PI / 7 PO).
- First conversion wrote the sandbox's temp path into each file header → fixed to the basename.

## 3. Implementation iterations

| # | Change | Why |
|---|---|---|
| 1 | `bench.py`: parser + NumPy bit-parallel simulator | thousands of cycles per call; a full attack takes seconds on a CPU |
| 2 | `locking.py`: RLL, FLL, SARLock, SFLL-HD (gate-level popcount + comparator) | the schemes the paper evaluates |
| 3 | Test: correct key ⇒ equivalent on 2000 patterns; wrong-key OER RLL 0.96 / FLL 1.0 / SARLock 0 / SFLL 0 | ✅ functional correctness |
| 4 | FLL draft had a hacky `exclude` on `_orig` names | removed; only already-locked nets are excluded |
| 5 | `power.py`: capacitance-weighted toggle count + Gaussian noise | standard DPA leakage model |
| 6 | `attack.py`: per-bit DPA, MIA distinguisher, marginalise unknown bits, iterate passes | paper's divide-and-conquer MIA |
| 7 | **First run:** RLL 56-59%, but SARLock 72-81% and SFLL 69% | unexpected: SAT-resilient schemes leaked |
| 8 | Added `depth` (local window) and `model="functional"` options to find the source | ablation |
| 9 | Depth-1 window ⇒ <50% | the key gate's own output toggles identically for both hypotheses (`x⊕k` toggles iff `x` toggles) → ties → biased guess |
| 10 | Ties now broken by a coin flip | removes a systematic bias below 50% |
| 11 | Single runs had high variance (same scheme 0.50 vs 0.81) | every experiment now averages over several lock seeds |
| 12 | Root cause of #7: the restore unit's comparator (`OR/AND` of `x_i⊕k_i`) switches in a key-dependent way. Under the **functional** leakage model (paper's setting), SFLL/SARLock fall to chance | reported as a finding, not hidden (README §Discussion) |
| 13 | `metrics.py`: eps, MI bound `I ≤ 2·eps` bits/trace, traces needed `≥ 1/(2·eps)` | provable part |
| 14 | `experiments.py` + CLI `LockPA.py` (lock / validate / traces / attack / bound / experiment) | LockForge-style workflow |
| 15 | Notebook generator `tools/make_notebook.py` → `LockPA_Demo.ipynb`, executed end to end | demo in the LockForge format |

## 4. Things the agent did NOT do (be explicit for grading)

- No SPICE-level power: power is simulated with a toggle-count model (CPU only, per the instructions).
- SFLL-HD's perturb unit is not resynthesised into the original logic, so its area overhead is
  overstated compared with the original SFLL paper.
- FLL uses greedy batches of 8 insertions between fault-impact recomputations (not 1), for speed.

## 5. Refinements after the first full run

| # | Problem seen in the results | Fix |
|---|---|---|
| 16 | E5 reported ε = 1.0 for every RLL/FLL key bit | ε was defined as "any functional net changes". The key gate's own output **always** changes, so the metric was saturated. Redefined ε as "a primary output changes" (the SAT-relevant quantity); E5 re-run: RLL ε 0.18–0.38, FLL 0.91–1.0 |
| 17 | Log-scale x-axis tick labels overlapped; legend covered data | explicit tick values; legend moved under the panels |
| 18 | Bound chart showed "10^-0.3 traces" for FLL | clipped at 1 trace, labelled "~1" |
| 19 | E6 summary first said "MIA ≥ CPA for every scheme"; RLL was 0.625 vs 0.633 | README text corrected to the measured numbers |
| 20 | README guessed a 25 min runtime | measured ≈ 5 min (file timestamps); corrected |

## 6. Reproducibility notes
- All randomness is seeded (`--seed`; experiments use lock seeds 0–3 and trace seeds 1000+seed).
- Under the functional model the two hypotheses give *identical* predictions, so every bit is
  decided by a seeded coin flip. That is why those rows are flat at ≈ 0.53 for every trace count.
