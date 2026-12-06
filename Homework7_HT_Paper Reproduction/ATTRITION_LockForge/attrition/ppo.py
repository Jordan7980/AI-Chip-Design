"""
attrition/ppo.py
=====================================================================
Proximal Policy Optimization (PPO) implemented in pure NumPy.

ATTRITION uses PPO as its RL algorithm. We reproduce it without any deep
-learning framework so it runs on a plain CPU with only NumPy:
  * a small two-hidden-layer actor-critic MLP (shared trunk, two heads),
  * categorical policy with INVALID-ACTION MASKING,
  * Generalized Advantage Estimation (GAE),
  * the clipped PPO surrogate objective + value loss + entropy bonus,
  * Adam optimizer,
  * hand-derived backprop (finite-difference gradient-checked in tests).

Why from scratch: the trigger-search MDP has a tiny observation/action
footprint, so a framework is unnecessary overhead. Writing the math out
also makes the learning signal auditable, which is the point of a
teaching reproduction.
=====================================================================
"""
from __future__ import annotations

import numpy as np

NEG = -1e9   # logit bias for illegal actions


def _softmax(logits):
    z = logits - logits.max(axis=-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=-1, keepdims=True)


class ActorCritic:
    """Two hidden layers (tanh), separate policy & value heads."""

    def __init__(self, obs_dim, act_dim, hidden=64, seed=0):
        rng = np.random.default_rng(seed)

        def init(fan_in, fan_out):
            # Xavier/Glorot for tanh layers.
            lim = np.sqrt(6.0 / (fan_in + fan_out))
            return rng.uniform(-lim, lim, size=(fan_in, fan_out)).astype(np.float64)

        self.W1 = init(obs_dim, hidden); self.b1 = np.zeros(hidden)
        self.W2 = init(hidden, hidden);  self.b2 = np.zeros(hidden)
        self.Wp = init(hidden, act_dim) * 0.01; self.bp = np.zeros(act_dim)
        self.Wv = init(hidden, 1);       self.bv = np.zeros(1)
        self.params = ["W1", "b1", "W2", "b2", "Wp", "bp", "Wv", "bv"]

    # ------------------------------------------------------------------ #
    def forward(self, x, action_mask=None):
        """x: (B, obs_dim). Returns probs (B,A), value (B,), cache."""
        z1 = x @ self.W1 + self.b1;  a1 = np.tanh(z1)
        z2 = a1 @ self.W2 + self.b2; a2 = np.tanh(z2)
        logits = a2 @ self.Wp + self.bp
        if action_mask is not None:
            logits = np.where(action_mask, logits, NEG)
        probs = _softmax(logits)
        value = (a2 @ self.Wv + self.bv)[:, 0]
        cache = dict(x=x, z1=z1, a1=a1, z2=z2, a2=a2,
                     logits=logits, probs=probs, mask=action_mask)
        return probs, value, cache

    # ------------------------------------------------------------------ #
    def loss_and_grads(self, batch, clip=0.2, c_v=0.5, c_e=0.01):
        """Compute the PPO loss and gradients for every parameter.

        batch keys: obs (B,O), act (B,), mask (B,A) bool, old_logp (B,),
                    adv (B,), ret (B,)
        """
        x = batch["obs"]; act = batch["act"]; mask = batch["mask"]
        old_logp = batch["old_logp"]; adv = batch["adv"]; ret = batch["ret"]
        B = x.shape[0]

        probs, value, cache = self.forward(x, mask)
        a2 = cache["a2"]; a1 = cache["a1"]
        logp = np.log(probs[np.arange(B), act] + 1e-12)

        # ---- policy (clipped surrogate) --------------------------------
        ratio = np.exp(logp - old_logp)
        unclipped = ratio * adv
        clipped = np.clip(ratio, 1 - clip, 1 + clip) * adv
        obj = np.minimum(unclipped, clipped)
        pg_loss = -obj.mean()
        # grad of pg_loss wrt logp: flows through ratio only where unclipped
        # term is the active (minimum) one.
        active = (unclipped <= clipped).astype(np.float64)
        dpg_dlogp = -(adv * ratio * active) / B          # (B,)

        # ---- entropy bonus ---------------------------------------------
        logp_all = np.log(probs + 1e-12)
        ent = -(probs * logp_all).sum(axis=1)            # (B,)
        ent_loss = -c_e * ent.mean()

        # ---- value loss -------------------------------------------------
        v_err = value - ret
        v_loss = c_v * (v_err ** 2).mean()
        dL_dvalue = c_v * 2.0 * v_err / B                # (B,)

        total = pg_loss + v_loss + ent_loss

        # ---- backprop into logits --------------------------------------
        # policy term: d logp_a/d logits_j = (1[j==a] - p_j)
        onehot = np.zeros_like(probs); onehot[np.arange(B), act] = 1.0
        dlogits = dpg_dlogp[:, None] * (onehot - probs)   # (B,A)

        # entropy term: d(ent_loss)/d logits_k = (c_e/B) * p_k*(log p_k + H)
        safe_plogp = np.where(probs > 0, probs * logp_all, 0.0)
        H = -safe_plogp.sum(axis=1, keepdims=True)        # (B,1) == ent
        d_ent = (c_e / B) * probs * (logp_all + H)
        d_ent = np.where(probs > 1e-12, d_ent, 0.0)
        dlogits += d_ent

        # ---- backprop through the network ------------------------------
        grads = {p: 0.0 for p in self.params}
        # policy head
        grads["Wp"] = a2.T @ dlogits
        grads["bp"] = dlogits.sum(axis=0)
        da2 = dlogits @ self.Wp.T                          # (B,H)
        # value head
        dv = dL_dvalue[:, None]                            # (B,1)
        grads["Wv"] = a2.T @ dv
        grads["bv"] = dv.sum(axis=0)
        da2 += dv @ self.Wv.T
        # trunk layer 2
        dz2 = da2 * (1 - a2 ** 2)
        grads["W2"] = a1.T @ dz2
        grads["b2"] = dz2.sum(axis=0)
        da1 = dz2 @ self.W2.T
        # trunk layer 1
        dz1 = da1 * (1 - a1 ** 2)
        grads["W1"] = cache["x"].T @ dz1
        grads["b1"] = dz1.sum(axis=0)

        info = dict(pg_loss=float(pg_loss), v_loss=float(v_loss),
                    entropy=float(ent.mean()), total=float(total),
                    approx_kl=float((old_logp - logp).mean()))
        return total, grads, info


class Adam:
    def __init__(self, model: ActorCritic, lr=3e-3, betas=(0.9, 0.999), eps=1e-8):
        self.m = model; self.lr = lr; self.b1, self.b2 = betas; self.eps = eps
        self.t = 0
        self._m = {p: np.zeros_like(getattr(model, p)) for p in model.params}
        self._v = {p: np.zeros_like(getattr(model, p)) for p in model.params}

    def step(self, grads, max_norm=0.5):
        # global grad-norm clipping for stability
        total = np.sqrt(sum(float((grads[p] ** 2).sum()) for p in self.m.params)) + 1e-12
        scale = min(1.0, max_norm / total)
        self.t += 1
        for p in self.m.params:
            g = grads[p] * scale
            self._m[p] = self.b1 * self._m[p] + (1 - self.b1) * g
            self._v[p] = self.b2 * self._v[p] + (1 - self.b2) * (g * g)
            mhat = self._m[p] / (1 - self.b1 ** self.t)
            vhat = self._v[p] / (1 - self.b2 ** self.t)
            setattr(self.m, p, getattr(self.m, p) - self.lr * mhat / (np.sqrt(vhat) + self.eps))


# ---------------------------------------------------------------------- #
# GAE
# ---------------------------------------------------------------------- #
def compute_gae(rewards, values, dones, last_value=0.0, gamma=0.99, lam=0.95):
    """Generalized Advantage Estimation over a concatenated set of episodes.
    `dones[t]` marks the last step of an episode (bootstrap resets there)."""
    T = len(rewards)
    adv = np.zeros(T, dtype=np.float64)
    gae = 0.0
    next_value = last_value
    for t in reversed(range(T)):
        nonterminal = 0.0 if dones[t] else 1.0
        delta = rewards[t] + gamma * next_value * nonterminal - values[t]
        gae = delta + gamma * lam * nonterminal * gae
        adv[t] = gae
        next_value = values[t]
    ret = adv + np.asarray(values)
    return adv, ret
