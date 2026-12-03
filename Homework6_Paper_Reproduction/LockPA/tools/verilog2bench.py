#!/usr/bin/env python3
"""Convert a flat gate-level Verilog netlist (primitive gates only: and, nand,
or, nor, xor, xnor, not, buf) into the ISCAS .bench format used by LockForge.

Usage:  python tools/verilog2bench.py c432.v c432.bench
"""
import os
import re
import sys

PRIMS = {"and": "AND", "nand": "NAND", "or": "OR", "nor": "NOR",
         "xor": "XOR", "xnor": "XNOR", "not": "NOT", "buf": "BUF"}


def convert(vtext):
    vtext = re.sub(r"//.*", "", vtext)                  # strip line comments
    vtext = re.sub(r"/\*.*?\*/", "", vtext, flags=re.S)  # strip block comments
    stmts = [s.strip() for s in vtext.replace("\n", " ").split(";")]
    ins, outs, gates = [], [], []
    for s in stmts:
        if not s:
            continue
        kw = s.split()[0]
        if kw == "input":
            ins += [x.strip() for x in s[len("input"):].split(",") if x.strip()]
        elif kw == "output":
            outs += [x.strip() for x in s[len("output"):].split(",") if x.strip()]
        elif kw in PRIMS:
            m = re.match(r"\w+\s+\w*\s*\((.*)\)", s)
            pins = [p.strip() for p in m.group(1).split(",")]
            gates.append((pins[0], PRIMS[kw], pins[1:]))
        elif kw == "assign":                              # assign a = b;
            lhs, rhs = [x.strip() for x in s[len("assign"):].split("=")]
            gates.append((lhs, "BUF", [rhs]))
    lines = [f"INPUT({i})" for i in ins] + [f"OUTPUT({o})" for o in outs]
    lines += [f"{o} = {t}({', '.join(a)})" for o, t, a in gates]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        txt = convert(f.read())
    with open(sys.argv[2], "w") as f:
        f.write(f"# converted from {os.path.basename(sys.argv[1])} (ISCAS-85, circuitgraph netlists)\n" + txt)
