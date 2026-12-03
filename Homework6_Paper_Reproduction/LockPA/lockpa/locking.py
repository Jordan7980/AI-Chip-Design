"""Logic-locking schemes evaluated in the paper.

* RLL      - Random Logic Locking (EPIC): XOR/XNOR key gates on random nets.
* FLL      - Fault-analysis based Logic Locking: key gates on the nets with the
             highest fault impact  FI = NoP0*NoO0 + NoP1*NoO1.
* SARLock  - SAT-attack resilient point-function locking.
* SFLL-HD  - Stripped-Functionality Logic Locking (Hamming distance h);
             h = 0 is TTLock.

RLL / FLL are the "traditional" schemes the paper breaks with DPA.
SARLock / SFLL-HD are SAT-attack resilient; the paper's central claim is that
SAT-attack resilience also gives (provable) resilience against DPA.
Every function returns (locked_circuit, correct_key_list).
"""
import numpy as np

from .bench import KEY_PREFIX, simulate, random_patterns, _eval


# ------------------------------------------------------------- small helpers
def _new_keys(c, k):
    start = len(c.key_inputs)
    names = [f"{KEY_PREFIX}{start + i}" for i in range(k)]
    c.inputs.extend(names)
    return names


def _insert_on_net(c, net, gate_type, key_name):
    """Put a key gate on gate-driven net `net` without renaming the net seen by
    its fanouts:   net = KEYGATE(net_orig, key)."""
    orig = c.fresh(f"{net}_orig")
    c.gates[orig] = c.gates.pop(net)
    c.gates[net] = (gate_type, [orig, key_name])
    c._order = None


def _tree(c, gtype, nets, base):
    """Balanced tree of 2-input gates (gtype in AND/OR/XOR)."""
    nets = list(nets)
    if len(nets) == 1:
        return nets[0]
    while len(nets) > 1:
        nxt = []
        for i in range(0, len(nets) - 1, 2):
            o = c.fresh(base)
            c.add_gate(o, gtype, [nets[i], nets[i + 1]])
            nxt.append(o)
        if len(nets) % 2:
            nxt.append(nets[-1])
        nets = nxt
    return nets[0]


def _not(c, net, base):
    o = c.fresh(base)
    c.add_gate(o, "NOT", [net])
    return o


def _add_vectors(c, a, b, base):
    """Ripple-carry addition of two LSB-first bit vectors (gate level)."""
    out, carry = [], None
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else None
        y = b[i] if i < len(b) else None
        terms = [t for t in (x, y, carry) if t is not None]
        if len(terms) == 1:
            out.append(terms[0]); carry = None
        elif len(terms) == 2:                       # half adder
            s = c.fresh(base); c.add_gate(s, "XOR", terms)
            co = c.fresh(base); c.add_gate(co, "AND", terms)
            out.append(s); carry = co
        else:                                       # full adder
            p = c.fresh(base); c.add_gate(p, "XOR", [x, y])
            s = c.fresh(base); c.add_gate(s, "XOR", [p, carry])
            g1 = c.fresh(base); c.add_gate(g1, "AND", [x, y])
            g2 = c.fresh(base); c.add_gate(g2, "AND", [p, carry])
            co = c.fresh(base); c.add_gate(co, "OR", [g1, g2])
            out.append(s); carry = co
    if carry is not None:
        out.append(carry)
    return out


def _popcount(c, bits, base):
    vecs = [[b] for b in bits]
    while len(vecs) > 1:
        nxt = []
        for i in range(0, len(vecs) - 1, 2):
            nxt.append(_add_vectors(c, vecs[i], vecs[i + 1], base))
        if len(vecs) % 2:
            nxt.append(vecs[-1])
        vecs = nxt
    return vecs[0]


def _eq_const(c, bits, value, base):
    """1 iff the LSB-first bit vector equals the integer constant `value`."""
    if value >= (1 << len(bits)):
        raise ValueError("constant does not fit")
    lits = [b if (value >> i) & 1 else _not(c, b, base) for i, b in enumerate(bits)]
    return _tree(c, "AND", lits, base)


def _hd_equals(c, x_nets, key_nets_or_bits, h, base, const=False):
    """[HD(x, k) == h].  If const, k is a list of 0/1 constants (perturb unit,
    hard-wired secret key); otherwise k are key-input nets (restore unit)."""
    diff = []
    for x, k in zip(x_nets, key_nets_or_bits):
        if const:
            diff.append(_not(c, x, base) if k else x)     # x XOR const
        else:
            d = c.fresh(base); c.add_gate(d, "XOR", [x, k]); diff.append(d)
    if h == 0:                                            # TTLock: all equal
        nz = _tree(c, "OR", diff, base)
        return _not(c, nz, base)
    return _eq_const(c, _popcount(c, diff, base), h, base)


def _xor_into_output(c, out, flip_net, base):
    """out := out XOR flip  (output name unchanged)."""
    orig = c.fresh(f"{out}_orig")
    c.gates[orig] = c.gates.pop(out)
    c.gates[out] = ("XOR", [orig, flip_net])
    c._order = None


def _pick_output(c, rng):
    """Protect the output with the largest fan-in cone (most valuable)."""
    sizes = []
    for o in c.outputs:
        seen, stack = set(), [o]
        while stack:
            n = stack.pop()
            if n in c.gates and n not in seen:
                seen.add(n); stack.extend(c.gates[n][1])
        sizes.append(len(seen))
    return c.outputs[int(np.argmax(sizes))]


# ------------------------------------------------------------------- schemes
def lock_rll(orig, k, rng):
    c = orig.copy()
    cands = [g for g in c.gates]
    nets = rng.choice(cands, size=k, replace=False)
    key = rng.integers(0, 2, size=k).tolist()
    for net, kname, b in zip(nets, _new_keys(c, k), key):
        _insert_on_net(c, str(net), "XNOR" if b else "XOR", kname)
    return c, key


def fault_impact(c, key, rng, n_patterns=512, exclude=()):
    """FI(n) = NoP0*NoO0 + NoP1*NoO1 for every gate net (stuck-at simulation)."""
    pats = random_patterns(n_patterns, len(c.primary_inputs), rng)
    good = simulate(c, pats, key)
    good_out = np.stack([good[o] for o in c.outputs], 1)
    order = c.topo_order()
    pos = {g: i for i, g in enumerate(order)}
    fi = {}
    for net in order:
        if net in exclude:
            continue
        score = 0
        for sa in (False, True):
            vals = dict(good)
            vals[net] = np.full(n_patterns, sa)
            for g in order[pos[net] + 1:]:
                t, f = c.gates[g]
                vals[g] = _eval(t, [vals[x] for x in f])
            diff = np.stack([vals[o] for o in c.outputs], 1) ^ good_out
            nop = int(diff.any(1).sum()); noo = int(diff.sum())
            score += nop * noo
        fi[net] = score
    return fi


def lock_fll(orig, k, rng, batch=8, n_patterns=256):
    """Greedy FLL: recompute fault impact after every `batch` insertions."""
    c = orig.copy()
    key_all = []
    locked = set()
    while len(key_all) < k:
        cur_key = key_all  # key inputs already inserted take their correct value
        fi = fault_impact(c, cur_key, rng, n_patterns, exclude=locked)
        ranked = sorted(fi, key=fi.get, reverse=True)
        take = [n for n in ranked if n not in locked][:min(batch, k - len(key_all))]
        bits = rng.integers(0, 2, size=len(take)).tolist()
        for net, kname, b in zip(take, _new_keys(c, len(take)), bits):
            _insert_on_net(c, net, "XNOR" if b else "XOR", kname)
            locked.add(net)
        key_all = key_all + bits
    return c, key_all


def lock_sarlock(orig, k, rng):
    c = orig.copy()
    k = min(k, len(c.primary_inputs))
    xs = [str(x) for x in rng.choice(c.primary_inputs, size=k, replace=False)]
    key = rng.integers(0, 2, size=k).tolist()
    kn = _new_keys(c, k)
    eq_xk = _hd_equals(c, xs, kn, 0, "sar_cmp")                 # X == K
    lits = [kk if b else _not(c, kk, "sar_msk") for kk, b in zip(kn, key)]
    k_is_correct = _tree(c, "AND", lits, "sar_msk")             # K == K*
    flip = c.fresh("sar_flip")
    c.add_gate(flip, "AND", [eq_xk, _not(c, k_is_correct, "sar_msk")])
    _xor_into_output(c, _pick_output(c, rng), flip, "sar")
    return c, key


def lock_sfll_hd(orig, k, rng, h=0):
    c = orig.copy()
    k = min(k, len(c.primary_inputs))
    xs = [str(x) for x in rng.choice(c.primary_inputs, size=k, replace=False)]
    key = rng.integers(0, 2, size=k).tolist()
    out = _pick_output(c, rng)
    perturb = _hd_equals(c, xs, key, h, "sfll_pert", const=True)  # strip
    _xor_into_output(c, out, perturb, "sfll")
    kn = _new_keys(c, k)
    restore = _hd_equals(c, xs, kn, h, "sfll_rest")              # restore
    _xor_into_output(c, out, restore, "sfll")
    return c, key


SCHEMES = {
    "rll": lambda c, k, rng, **kw: lock_rll(c, k, rng),
    "fll": lambda c, k, rng, **kw: lock_fll(c, k, rng),
    "sarlock": lambda c, k, rng, **kw: lock_sarlock(c, k, rng),
    "sfll-hd": lambda c, k, rng, h=0, **kw: lock_sfll_hd(c, k, rng, h=h),
}


def lock(c, scheme, k, seed=0, **kw):
    rng = np.random.default_rng(seed)
    return SCHEMES[scheme](c, k, rng, **kw)
