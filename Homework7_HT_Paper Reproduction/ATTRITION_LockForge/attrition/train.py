"""
attrition/train.py
=====================================================================
PPO training loop that drives the TriggerEnv to discover large,
mutually-compatible rare-net triggers (the ATTRITION attack search).

How to think about the loop:
  * Each ITERATION collects a batch of complete episodes by sampling the
    current policy (always from LEGAL actions via the env's action mask).
  * We score every episode and remember the BEST trigger ever seen (the
    largest compatible rare-net set). RL here is a search procedure; the
    policy's job is to make large-trigger episodes more and more likely.
  * We compute GAE advantages, then run several epochs of clipped PPO
    updates on the collected transitions.
=====================================================================
"""
from __future__ import annotations

import numpy as np
from .env import TriggerEnv
from .ppo import ActorCritic, Adam, compute_gae


def _run_episode(env: TriggerEnv, model: ActorCritic, rng, start=None):
    """Sample one episode; return per-step transitions and the final trigger."""
    obs = env.reset(start=start)
    traj = []
    while not env.done:
        mask = env.legal_actions()
        if not mask.any():
            break
        probs, value, _ = model.forward(obs[None, :], mask[None, :])
        p = probs[0]
        a = int(rng.choice(len(p), p=p / p.sum()))
        logp = float(np.log(p[a] + 1e-12))
        nobs, r, done, info = env.step(a)
        traj.append(dict(obs=obs, act=a, mask=mask.copy(),
                         logp=logp, val=float(value[0]), rew=r, done=done))
        obs = nobs
    return traj, list(env.selected)


def train_ppo(pool, target_size=4, iterations=60, episodes_per_iter=16,
              hidden=64, lr=3e-3, epochs=4, minibatch=256, gamma=0.99,
              lam=0.95, clip=0.2, c_v=0.5, c_e=0.02, seed=0, verbose=True):
    """Run PPO and return (best_trigger_indices, model, history).

    best_trigger_indices : the largest compatible rare-net set found.
    history : per-iteration metrics for plotting / analysis.
    """
    rng = np.random.default_rng(seed)
    env = TriggerEnv(pool, target_size=target_size, seed=seed)
    model = ActorCritic(env.obs_dim, env.act_dim, hidden=hidden, seed=seed)
    opt = Adam(model, lr=lr)

    best_trigger, best_size = [], -1
    history = {"iter": [], "mean_size": [], "max_size": [],
               "mean_return": [], "entropy": [], "pg_loss": [], "v_loss": []}

    for it in range(iterations):
        # ---- collect rollouts -----------------------------------------
        obs_b, act_b, mask_b, logp_b, val_b, rew_b, done_b = ([] for _ in range(7))
        sizes, returns = [], []
        for _ in range(episodes_per_iter):
            traj, trigger = _run_episode(env, model, rng)
            if len(trigger) > best_size and pool.is_compatible(trigger):
                best_size, best_trigger = len(trigger), list(trigger)
            sizes.append(len(trigger))
            ep_ret = 0.0
            for t in traj:
                obs_b.append(t["obs"]); act_b.append(t["act"])
                mask_b.append(t["mask"]); logp_b.append(t["logp"])
                val_b.append(t["val"]); rew_b.append(t["rew"]); done_b.append(t["done"])
                ep_ret += t["rew"]
            returns.append(ep_ret)

        if len(obs_b) == 0:
            continue
        obs_b = np.asarray(obs_b); act_b = np.asarray(act_b)
        mask_b = np.asarray(mask_b); logp_b = np.asarray(logp_b)
        val_b = np.asarray(val_b); rew_b = np.asarray(rew_b)
        done_b = np.asarray(done_b)

        adv, ret = compute_gae(rew_b, val_b, done_b, gamma=gamma, lam=lam)
        adv = (adv - adv.mean()) / (adv.std() + 1e-8)   # normalize advantages

        # ---- PPO update (several epochs over minibatches) --------------
        N = len(obs_b); last_info = {}
        for _ in range(epochs):
            perm = rng.permutation(N)
            for s in range(0, N, minibatch):
                mb = perm[s:s + minibatch]
                batch = dict(obs=obs_b[mb], act=act_b[mb], mask=mask_b[mb],
                             old_logp=logp_b[mb], adv=adv[mb], ret=ret[mb])
                _, grads, last_info = model.loss_and_grads(batch, clip=clip,
                                                           c_v=c_v, c_e=c_e)
                opt.step(grads)

        history["iter"].append(it)
        history["mean_size"].append(float(np.mean(sizes)))
        history["max_size"].append(int(np.max(sizes)))
        history["mean_return"].append(float(np.mean(returns)))
        history["entropy"].append(last_info.get("entropy", 0.0))
        history["pg_loss"].append(last_info.get("pg_loss", 0.0))
        history["v_loss"].append(last_info.get("v_loss", 0.0))

        if verbose and (it % max(1, iterations // 10) == 0 or it == iterations - 1):
            print(f"  iter {it:3d} | mean trigger size {np.mean(sizes):4.2f} "
                  f"| max {np.max(sizes):2d} | best-ever {best_size:2d} "
                  f"| ret {np.mean(returns):5.2f} | H {last_info.get('entropy',0):.3f}")

    return best_trigger, model, history
