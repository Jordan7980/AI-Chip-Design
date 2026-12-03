"""BENCH netlist parsing, writing and bit-parallel logic simulation.

A circuit is stored as:
    inputs  : list of primary-input names (key inputs included, named KEYINPUT*)
    outputs : list of primary-output names
    gates   : dict  net_name -> (GATE_TYPE, [fanin names])
Simulation is vectorised with NumPy: every net holds a bool array with one
entry per input pattern, so thousands of clock cycles are simulated at once.
"""
import re
from collections import defaultdict

import numpy as np

KEY_PREFIX = "KEYINPUT"
_GATE_RE = re.compile(r"^\s*(\S+)\s*=\s*(\w+)\s*\((.*)\)\s*$")


class Circuit:
    def __init__(self, name="circuit"):
        self.name = name
        self.inputs = []
        self.outputs = []
        self.gates = {}
        self._order = None

    # ------------------------------------------------------------------ basics
    def copy(self):
        c = Circuit(self.name)
        c.inputs = list(self.inputs)
        c.outputs = list(self.outputs)
        c.gates = {k: (t, list(f)) for k, (t, f) in self.gates.items()}
        return c

    @property
    def key_inputs(self):
        ks = [i for i in self.inputs if i.startswith(KEY_PREFIX)]
        return sorted(ks, key=lambda s: int(re.sub(r"\D", "", s) or 0))

    @property
    def primary_inputs(self):
        return [i for i in self.inputs if not i.startswith(KEY_PREFIX)]

    def add_gate(self, out, gtype, fanins):
        assert out not in self.gates and out not in self.inputs, out
        self.gates[out] = (gtype.upper(), list(fanins))
        self._order = None

    def fresh(self, base):
        """Return an unused net name derived from `base`."""
        i = 0
        while f"{base}_{i}" in self.gates or f"{base}_{i}" in self.inputs:
            i += 1
        return f"{base}_{i}"

    def fanouts(self):
        fo = defaultdict(list)
        for g, (_, fi) in self.gates.items():
            for f in fi:
                fo[f].append(g)
        return fo

    def topo_order(self):
        if self._order is not None:
            return self._order
        indeg = {g: 0 for g in self.gates}
        fo = self.fanouts()
        for g, (_, fi) in self.gates.items():
            indeg[g] = sum(1 for f in fi if f in self.gates)
        ready = [g for g, d in indeg.items() if d == 0]
        order = []
        while ready:
            g = ready.pop()
            order.append(g)
            for h in fo.get(g, []):
                indeg[h] -= 1
                if indeg[h] == 0:
                    ready.append(h)
        if len(order) != len(self.gates):
            raise ValueError("combinational loop detected")
        self._order = order
        return order

    def transitive_fanout(self, net):
        fo = self.fanouts()
        seen, stack = set(), [net]
        while stack:
            n = stack.pop()
            for g in fo.get(n, []):
                if g not in seen:
                    seen.add(g)
                    stack.append(g)
        return seen

    def stats(self):
        return {"inputs": len(self.primary_inputs), "key_inputs": len(self.key_inputs),
                "outputs": len(self.outputs), "gates": len(self.gates)}


# ---------------------------------------------------------------------- I/O
def parse_bench(text, name="circuit"):
    c = Circuit(name)
    for raw in text.splitlines():
        line = raw.split("#")[0].strip()
        if not line:
            continue
        if line.upper().startswith("INPUT("):
            c.inputs.append(line[line.index("(") + 1:line.rindex(")")].strip())
        elif line.upper().startswith("OUTPUT("):
            c.outputs.append(line[line.index("(") + 1:line.rindex(")")].strip())
        else:
            m = _GATE_RE.match(line)
            if not m:
                raise ValueError(f"cannot parse line: {raw}")
            out, gtype, args = m.groups()
            c.add_gate(out, gtype, [a.strip() for a in args.split(",") if a.strip()])
    return c


def read_bench(path):
    import os
    with open(path) as f:
        return parse_bench(f.read(), os.path.splitext(os.path.basename(path))[0])


def write_bench(c, path, header=""):
    lines = [f"# {h}" for h in header.splitlines()] if header else []
    lines += [f"INPUT({i})" for i in c.inputs]
    lines += [f"OUTPUT({o})" for o in c.outputs]
    for g in c.topo_order():
        t, fi = c.gates[g]
        lines.append(f"{g} = {t}({', '.join(fi)})")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


# --------------------------------------------------------------- simulation
def _eval(gtype, vals):
    if gtype in ("BUF", "BUFF"):
        return vals[0]
    if gtype == "NOT":
        return ~vals[0]
    if gtype in ("AND", "NAND"):
        r = vals[0]
        for v in vals[1:]:
            r = r & v
        return ~r if gtype == "NAND" else r
    if gtype in ("OR", "NOR"):
        r = vals[0]
        for v in vals[1:]:
            r = r | v
        return ~r if gtype == "NOR" else r
    if gtype in ("XOR", "XNOR"):
        r = vals[0]
        for v in vals[1:]:
            r = r ^ v
        return ~r if gtype == "XNOR" else r
    raise ValueError(f"unsupported gate {gtype}")


def simulate(c, pi_patterns, key=None):
    """Simulate circuit `c`.

    pi_patterns : bool array (N, #primary_inputs) - one row per clock cycle
    key         : sequence of 0/1 for c.key_inputs (constant over all cycles)
    returns     : dict net -> bool array of length N (every net, inputs included)
    """
    pi_patterns = np.asarray(pi_patterns, dtype=bool)
    n = pi_patterns.shape[0]
    vals = {}
    for j, p in enumerate(c.primary_inputs):
        vals[p] = pi_patterns[:, j]
    kin = c.key_inputs
    if kin:
        if key is None:
            raise ValueError("locked circuit needs a key")
        for k, b in zip(kin, key):
            vals[k] = np.full(n, bool(int(b)))
    for g in c.topo_order():
        t, fi = c.gates[g]
        vals[g] = _eval(t, [vals[f] for f in fi])
    return vals


def outputs(c, pi_patterns, key=None):
    v = simulate(c, pi_patterns, key)
    return np.stack([v[o] for o in c.outputs], axis=1)


def random_patterns(n, width, rng):
    return rng.integers(0, 2, size=(n, width)).astype(bool)


def key_to_str(key):
    return "".join(str(int(b)) for b in key)


def str_to_key(s):
    return [int(ch) for ch in s.strip()]
