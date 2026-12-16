"""Source trust as Beta(alpha, beta), pure functions. Weight in [0.2, 1.0]."""
from __future__ import annotations

HURDLE_PCT = 0.10   # net return must beat a small cost hurdle (and SPY where available)


def weight(alpha: float, beta: float) -> float:
    mean = alpha / (alpha + beta)
    return round(0.2 + 0.8 * mean, 3)


def update(alpha: float, beta: float, net_ret_pct: float, spy_ret_pct: float | None = None, step: float = 1.0) -> tuple[float, float]:
    """One closed trade: a win adds `step` to alpha, a loss adds `step` to beta (smoothing via the prior)."""
    beat = net_ret_pct > HURDLE_PCT and (spy_ret_pct is None or net_ret_pct > spy_ret_pct)
    return (alpha + step, beta) if beat else (alpha, beta + step)


def current(priors: dict, outcomes: list[dict]) -> dict:
    """priors: name -> {alpha, beta}; outcomes: rows {source, net_ret_pct, spy_ret_pct}. Returns name -> state."""
    st = {n: {"alpha": float(p["prior"]["alpha"]), "beta": float(p["prior"]["beta"]), "n": 0} for n, p in priors.items()}
    for o in outcomes:
        s = st.setdefault(o["source"], {"alpha": 2.0, "beta": 2.0, "n": 0})
        s["alpha"], s["beta"] = update(s["alpha"], s["beta"], o["net_ret_pct"], o.get("spy_ret_pct"))
        s["n"] += 1
    for s in st.values():
        s["weight"] = weight(s["alpha"], s["beta"])
    return st
