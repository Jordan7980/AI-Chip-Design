"""
attrition/trojan.py
=====================================================================
Construct the hardware-Trojan trigger from the selected rare nets and
insert a payload into a BENCH netlist.

Trigger
  Each selected rare net contributes a LITERAL that is 1 exactly at the
  net's rare value:
        rare_value == 1  ->  use the net directly
        rare_value == 0  ->  use NOT(net)
  The trigger is the AND of all literals, so TRIGGER == 1 only when every
  rare net is simultaneously at its rare value -> an astronomically rare,
  stealthy activation condition.

Payload
  A classic combinational HT: XOR the trigger into a victim primary output.
        out_locked = XOR(out_original, TRIGGER)
  When the trigger fires, the output bit flips; otherwise the circuit is
  functionally identical to the original. This is the standard HT model
  used to evaluate detection techniques.

Everything is emitted as a valid BENCH netlist so the result plugs back
into the same LockForge-style tooling (and any .bench consumer).
=====================================================================
"""
from __future__ import annotations

from .bench import Circuit

TRIG_PREFIX = "TROJ"


def build_trigger_lines(literals, prefix=TRIG_PREFIX):
    """Return (bench_lines, trigger_net_name) for the AND-tree of literals.

    literals : list of (net_name, rare_value)
    We build a left-folded AND tree with explicit 2-input gates so the
    netlist stays in a simple, synthesizable form.
    """
    lines = [f"# ==== {prefix} trigger (AND of {len(literals)} rare-net literals) ===="]
    terms = []
    for i, (net, rv) in enumerate(literals):
        if rv == 1:
            terms.append(net)
        else:
            inv = f"{prefix}_INV{i}"
            lines.append(f"{inv} = NOT({net})")
            terms.append(inv)

    if len(terms) == 1:
        trig = f"{prefix}_TRIGGER"
        lines.append(f"{trig} = BUF({terms[0]})")
        return lines, trig

    # left-fold AND tree
    acc = terms[0]
    for k in range(1, len(terms)):
        nxt = f"{prefix}_AND{k}" if k < len(terms) - 1 else f"{prefix}_TRIGGER"
        lines.append(f"{nxt} = AND({acc}, {terms[k]})")
        acc = nxt
    return lines, acc


def insert_trojan(circuit: Circuit, literals, payload_output=None,
                  prefix=TRIG_PREFIX) -> tuple[str, dict]:
    """Insert the Trojan into `circuit` and return (new_bench_text, meta).

    payload_output : primary output to corrupt. Defaults to the first output.
    """
    if payload_output is None:
        # Pick the first output that is actually gate-driven (some benchmarks
        # route a primary input straight to an output, which has no driver line
        # to splice).
        gate_driven = [o for o in circuit.outputs if o in circuit.gates]
        if not gate_driven:
            raise ValueError("No gate-driven primary output to carry the payload.")
        payload_output = gate_driven[0]
    if payload_output not in circuit.outputs:
        raise ValueError(f"{payload_output} is not a primary output")
    if payload_output not in circuit.gates:
        raise ValueError(f"Output {payload_output} is not gate-driven; "
                         "cannot splice payload (would need a buffer).")

    trig_lines, trig_net = build_trigger_lines(literals, prefix)

    # Rebuild the netlist line-by-line, renaming the victim output's driver
    # from  `O = GATE(...)`  to  `O_orig = GATE(...)`  and appending the XOR.
    orig_name = f"{payload_output}_{prefix}_ORIG"
    new_lines = []
    spliced = False
    for raw in circuit.raw_lines:
        stripped = raw.split("#", 1)[0].strip()
        if stripped.startswith(f"{payload_output} ") and "=" in stripped \
                and stripped.split("=")[0].strip() == payload_output:
            # redirect the original driver to a renamed internal net
            new_lines.append(raw.replace(payload_output, orig_name, 1))
            spliced = True
        else:
            new_lines.append(raw)
    if not spliced:
        raise ValueError("Could not locate the output driver line to splice.")

    new_lines.append("")
    new_lines += trig_lines
    new_lines.append(f"# ==== {prefix} payload: XOR trigger into {payload_output} ====")
    new_lines.append(f"{payload_output} = XOR({orig_name}, {trig_net})")
    new_lines.append("")

    meta = {
        "trigger_nets": [n for n, _ in literals],
        "trigger_values": [v for _, v in literals],
        "trigger_size": len(literals),
        "trigger_net": trig_net,
        "payload_output": payload_output,
    }
    return "\n".join(new_lines), meta


def verify_payload(orig: Circuit, locked_text: str, literals, payload_output,
                   n_patterns=20000, seed=7, activating_input=None):
    """Sanity check the inserted Trojan:
      * functional equivalence to the original when the trigger is NOT active,
      * output flips when the trigger IS active.

    Because a good trigger almost never fires under random stimulus, pass an
    `activating_input` (e.g. RareNetPool.activating_input(idxs)) to directly
    prove the payload flips the victim output when the trigger is satisfied.
    Returns a dict of measured quantities.
    """
    import numpy as np
    from .bench import random_patterns
    locked = Circuit.from_text(locked_text)
    rng = np.random.default_rng(seed)
    X = random_patterns(n_patterns, len(orig.inputs), rng)

    # Map locked circuit's inputs to original order (they share names).
    assert locked.inputs == orig.inputs, "input list changed unexpectedly"

    vo = orig.simulate(X)
    vl = locked.simulate(X)

    # trigger activation per pattern
    trig = np.ones(n_patterns, dtype=bool)
    for net, rv in literals:
        col = vo[net].astype(bool)
        trig &= col if rv == 1 else ~col

    out_o = vo[payload_output].astype(bool)
    out_l = vl[payload_output].astype(bool)
    inactive = ~trig

    # Directed activation: feed a pattern that satisfies the trigger and
    # confirm the victim output flips vs. the Trojan-free circuit.
    directed_flip = None
    directed_ok = None
    if activating_input is not None:
        xi = np.asarray(activating_input, dtype=np.uint8)[None, :]
        o = orig.simulate(xi)[payload_output][0]
        l = locked.simulate(xi)[payload_output][0]
        # confirm the trigger really is satisfied by this pattern
        t = True
        vv = orig.simulate(xi)
        for net, rv in literals:
            t = t and (int(vv[net][0]) == rv)
        directed_ok = bool(t)
        directed_flip = bool(int(o) != int(l)) if t else None

    res = {
        "n_patterns": int(n_patterns),
        "random_trigger_activations": int(trig.sum()),
        "random_trigger_rate": float(trig.mean()),
        # when inactive: locked must equal original on the victim output
        "equiv_when_inactive": bool(np.all(out_o[inactive] == out_l[inactive])),
        # directed proof that the payload fires:
        "directed_trigger_satisfied": directed_ok,
        "directed_output_flips": directed_flip,
    }
    return res
