"""
attrition/bench.py
=====================================================================
BENCH netlist parser + vectorized combinational logic simulator.

This is the foundation every other module stands on. ATTRITION reasons
about *nets* and their *signal probabilities*, so we need two things:

  1. A parser that turns an ISCAS-style .bench file into a graph of
     gates (who drives whom).
  2. A fast simulator that, given many random input patterns at once,
     computes the logic value of every net. "Fast" matters because
     estimating a rare-net probability of ~0.01 reliably needs thousands
     of random patterns.

Design choice (the "how to think about it" part):
  We store each net's value across ALL patterns as one NumPy uint8 row
  of length `n_patterns`. Evaluating a gate is then a single vectorized
  bitwise op over that row (e.g. AND of two rows). Walking the gates once
  in topological order evaluates the whole circuit for every pattern in
  one pass. This is dramatically faster than looping per-pattern in Python.
=====================================================================
"""
from __future__ import annotations

import re
import numpy as np

# Gate types we understand. DFF is treated as a boundary (see parser note).
_GATE_TYPES = {"AND", "OR", "NAND", "NOR", "NOT", "XOR", "XNOR", "BUF", "MUX", "DFF"}

# A gate line looks like:   net = TYPE(in1, in2, ...)
_GATE_LINE = re.compile(r"^\s*([^\s=]+)\s*=\s*([A-Za-z]+)\s*\(([^)]*)\)\s*$")
_INPUT_LINE = re.compile(r"^\s*INPUT\s*\(\s*([^)]+?)\s*\)\s*$", re.IGNORECASE)
_OUTPUT_LINE = re.compile(r"^\s*OUTPUT\s*\(\s*([^)]+?)\s*\)\s*$", re.IGNORECASE)


class Circuit:
    """A parsed combinational BENCH netlist.

    Attributes
    ----------
    inputs   : list[str]           primary inputs, in declaration order
    outputs  : list[str]           primary outputs, in declaration order
    gates    : dict[str,(str,list) ]   net -> (gate_type, [fanin nets])
    order    : list[str]           topological evaluation order of gate nets
    nets     : list[str]           every signal name (inputs + gate outputs)
    """

    def __init__(self):
        self.inputs: list[str] = []
        self.outputs: list[str] = []
        self.gates: dict[str, tuple[str, list[str]]] = {}
        self.order: list[str] = []
        self.nets: list[str] = []
        self.raw_lines: list[str] = []   # preserved for faithful rewriting

    # ------------------------------------------------------------------ #
    # Parsing
    # ------------------------------------------------------------------ #
    @classmethod
    def from_file(cls, path: str) -> "Circuit":
        with open(path) as f:
            return cls.from_text(f.read())

    @classmethod
    def from_text(cls, text: str) -> "Circuit":
        c = cls()
        for raw in text.splitlines():
            c.raw_lines.append(raw)
            line = raw.split("#", 1)[0].strip()   # strip comments
            if not line:
                continue
            m = _INPUT_LINE.match(line)
            if m:
                c.inputs.append(m.group(1).strip())
                continue
            m = _OUTPUT_LINE.match(line)
            if m:
                c.outputs.append(m.group(1).strip())
                continue
            m = _GATE_LINE.match(line)
            if m:
                net, gtype, args = m.group(1), m.group(2).upper(), m.group(3)
                fanins = [a.strip() for a in args.split(",") if a.strip()]
                if gtype not in _GATE_TYPES:
                    raise ValueError(f"Unknown gate type {gtype!r} in line: {line}")
                c.gates[net] = (gtype, fanins)
                continue
            # Anything else (blank already handled) is ignored silently.
        c._finalize()
        return c

    def _finalize(self):
        """Compute topological order and the full net list.

        Why topological order: a gate can only be evaluated once all of its
        fan-in nets are known. Sorting the gates so that every net appears
        after its drivers lets us evaluate in a single forward pass.
        """
        # DFF outputs behave like pseudo-primary-inputs for a combinational
        # snapshot: we treat the DFF's own net as a free input if its driver
        # is not otherwise defined. (Our ISCAS-85 set is purely combinational,
        # so this branch is just defensive.)
        input_set = set(self.inputs)
        gate_nets = set(self.gates)

        # Kahn-style topological sort.
        from collections import deque
        indeg = {n: 0 for n in gate_nets}
        users: dict[str, list[str]] = {n: [] for n in gate_nets}
        for net, (_, fanins) in self.gates.items():
            for fi in fanins:
                if fi in gate_nets:
                    indeg[net] += 1
                    users[fi].append(net)
        q = deque([n for n in gate_nets if indeg[n] == 0])
        order = []
        while q:
            n = q.popleft()
            order.append(n)
            for u in users[n]:
                indeg[u] -= 1
                if indeg[u] == 0:
                    q.append(u)
        if len(order) != len(gate_nets):
            raise ValueError("Circuit has a combinational cycle (not supported).")
        self.order = order
        self.nets = list(self.inputs) + order

    # ------------------------------------------------------------------ #
    # Simulation
    # ------------------------------------------------------------------ #
    def simulate(self, input_bits: np.ndarray) -> dict[str, np.ndarray]:
        """Evaluate every net for a batch of input patterns.

        Parameters
        ----------
        input_bits : uint8 array, shape (n_patterns, n_inputs)
            Column j holds the values of self.inputs[j] across all patterns.

        Returns
        -------
        values : dict net_name -> uint8 array of shape (n_patterns,)
            The value of each net under every pattern.
        """
        input_bits = np.asarray(input_bits, dtype=np.uint8)
        if input_bits.ndim != 2 or input_bits.shape[1] != len(self.inputs):
            raise ValueError(
                f"input_bits must be (n_patterns, {len(self.inputs)})")

        val: dict[str, np.ndarray] = {}
        for j, name in enumerate(self.inputs):
            val[name] = input_bits[:, j]

        ones = None
        for net in self.order:
            gtype, fins = self.gates[net]
            if gtype == "BUF":
                val[net] = val[fins[0]]
            elif gtype == "NOT":
                val[net] = 1 - val[fins[0]]
            elif gtype == "DFF":
                # Combinational snapshot: pass-through its data input.
                val[net] = val[fins[0]]
            elif gtype == "MUX":
                # MUX(sel, a, b) -> sel ? b : a  (2:1); extra args ignored.
                sel, a, b = val[fins[0]], val[fins[1]], val[fins[2]]
                val[net] = np.where(sel == 1, b, a).astype(np.uint8)
            elif gtype in ("AND", "NAND"):
                acc = val[fins[0]].copy()
                for fi in fins[1:]:
                    acc &= val[fi]
                val[net] = acc if gtype == "AND" else (1 - acc)
            elif gtype in ("OR", "NOR"):
                acc = val[fins[0]].copy()
                for fi in fins[1:]:
                    acc |= val[fi]
                val[net] = acc if gtype == "OR" else (1 - acc)
            elif gtype in ("XOR", "XNOR"):
                acc = val[fins[0]].copy()
                for fi in fins[1:]:
                    acc ^= val[fi]
                val[net] = acc if gtype == "XOR" else (1 - acc)
            else:  # pragma: no cover - guarded by parser
                raise ValueError(f"Cannot simulate gate type {gtype}")
        return val

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def internal_nets(self) -> list[str]:
        """Nets that are candidate Trojan-trigger sites: all gate outputs
        (classic HT triggers tap internal nets, not primary outputs)."""
        out = set(self.outputs)
        return [n for n in self.order if n not in out]

    def stats(self) -> dict:
        return {
            "Inputs": len(self.inputs),
            "Outputs": len(self.outputs),
            "Gates": len(self.gates),
            "Nets": len(self.nets),
        }

    def __repr__(self):
        s = self.stats()
        return (f"<Circuit inputs={s['Inputs']} outputs={s['Outputs']} "
                f"gates={s['Gates']}>")


def random_patterns(n_patterns: int, n_inputs: int, rng: np.random.Generator) -> np.ndarray:
    """Uniform random input stimulus: the standard way to estimate signal
    probabilities when no functional test set is available."""
    return rng.integers(0, 2, size=(n_patterns, n_inputs), dtype=np.uint8)
