#!/usr/bin/env python3
"""
prepare_benchmarks.py
=====================================================================
Open-source benchmark preparation for the ATTRITION reproduction.

WHY THIS EXISTS (bottleneck + replacement strategy)
-------------------------------------------------------------------
The ATTRITION paper (Gohil et al., CCS 2022) evaluates on standard
ISCAS-85 / ISCAS-89 and larger gate-level benchmarks. The authors'
repository ships a few HT-infested designs but NOT a clean, ready-to-run
set of ISCAS .bench files, and the canonical ISCAS distribution is not
openly hosted in a stable location.

Replacement strategy (fully open source, no proprietary data):
  * We use the `circuitgraph` PyPI package, which bundles the ISCAS-85,
    ISCAS-89 and EPFL netlists as *generic-gate* structural Verilog
    (the `<name>g.v` files: and/or/nand/nor/not/xor/xnor/buf primitives).
  * We convert that structural Verilog to the .bench format that the
    LockForge workflow (and classic HT/locking tooling) expects.

If you DO have access to the original ISCAS .bench files, just drop them
into this `benchmarks/` directory; every downstream tool reads .bench
directly and does not depend on this converter.
=====================================================================
"""
import os
import re
import sys

# Gate primitives used by the generic-gate ("...g.v") netlists, mapped to
# the BENCH keyword. BENCH uses the same names, upper-cased.
GATE_MAP = {
    "and": "AND", "or": "OR", "nand": "NAND", "nor": "NOR",
    "not": "NOT", "xor": "XOR", "xnor": "XNOR", "buf": "BUF",
}

# A structural gate instance looks like:  nand g44__7837 (N22, n_0, n_3);
# -> output is the FIRST port, the rest are inputs.
GATE_RE = re.compile(
    r"^\s*(and|or|nand|nor|not|xor|xnor|buf)\s+\S+\s*\(([^)]*)\)\s*;",
    re.IGNORECASE,
)
PORT_RE = re.compile(r"^\s*(input|output)\s+(.*?);",
                     re.IGNORECASE | re.DOTALL | re.MULTILINE)


def verilog_to_bench(vtext: str) -> str:
    """Convert a single generic-gate structural Verilog module to BENCH.

    Thinking behind each step:
      1. Collect primary inputs/outputs from `input`/`output` declarations.
      2. Each gate line `gatetype inst (out, in1, in2, ...)` becomes a
         BENCH assignment `out = GATE(in1, in2, ...)`.
      3. BENCH requires INPUT()/OUTPUT() declarations and gate lines; wires
         are implicit, so we drop `wire` declarations.
    """
    inputs, outputs, gates = [], [], []

    # --- ports: `input a, b, c;` possibly spanning lines -----------------
    for m in PORT_RE.finditer(vtext):
        kind = m.group(1).lower()
        names = [n.strip() for n in m.group(2).replace("\n", " ").split(",")]
        names = [n for n in names if n]
        if kind == "input":
            inputs.extend(names)
        else:
            outputs.extend(names)

    # --- gates -----------------------------------------------------------
    for line in vtext.splitlines():
        m = GATE_RE.match(line)
        if not m:
            continue
        gtype = GATE_MAP[m.group(1).lower()]
        ports = [p.strip() for p in m.group(2).split(",") if p.strip()]
        out, ins = ports[0], ports[1:]
        gates.append(f"{out} = {gtype}({', '.join(ins)})")

    # De-dup while preserving order (ports can be repeated in `wire` echoes)
    seen = set()
    inputs = [x for x in inputs if not (x in seen or seen.add(x))]
    seen = set()
    outputs = [x for x in outputs if not (x in seen or seen.add(x))]

    lines = ["# Converted from generic-gate Verilog (circuitgraph) to BENCH",
             "# Open-source ISCAS substitute for the ATTRITION reproduction", ""]
    lines += [f"INPUT({n})" for n in inputs]
    lines.append("")
    lines += [f"OUTPUT({n})" for n in outputs]
    lines.append("")
    lines += gates
    lines.append("")
    return "\n".join(lines)


# ISCAS-85 (combinational) + a couple of small ISCAS-89 combinational-ized.
# We prefer combinational circuits because ATTRITION's rare-net / trigger
# analysis is defined on combinational logic (sequential nets are handled
# by cutting flip-flops; out of scope for a CPU-only teaching reproduction).
DEFAULT_SET = [
    "c432", "c499", "c880", "c1355", "c1908",
    "c2670", "c3540", "c5315", "c6288", "c7552",
]


def main():
    out_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        import circuitgraph as cg
    except ImportError:
        print("ERROR: `circuitgraph` is required to prepare benchmarks.\n"
              "       Run: pip install circuitgraph\n"
              "       (or drop your own .bench files into this directory).",
              file=sys.stderr)
        sys.exit(1)

    src = os.path.join(os.path.dirname(cg.__file__), "netlists")
    wanted = sys.argv[1:] or DEFAULT_SET
    made = []
    for name in wanted:
        vpath = os.path.join(src, f"{name}g.v")        # generic-gate version
        if not os.path.exists(vpath):
            vpath = os.path.join(src, f"{name}.v")
        if not os.path.exists(vpath):
            print(f"  [skip] {name}: no source netlist in circuitgraph")
            continue
        bench = verilog_to_bench(open(vpath).read())
        dst = os.path.join(out_dir, f"{name}.bench")
        with open(dst, "w") as f:
            f.write(bench)
        n_in = bench.count("INPUT(")
        n_out = bench.count("OUTPUT(")
        n_gate = sum(1 for l in bench.splitlines()
                     if "=" in l and not l.startswith(("INPUT", "OUTPUT", "#")))
        made.append(name)
        print(f"  [ok]  {name}.bench  (inputs={n_in}, outputs={n_out}, gates={n_gate})")

    print(f"\nPrepared {len(made)} benchmark(s) in {out_dir}")


if __name__ == "__main__":
    main()
