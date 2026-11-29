"""Exact probabilities, prize statistics and batch analysis.

What the player can and cannot change
-------------------------------------
* The probability of each prize rank is the same for every grid (hypergeometric
  law, see games.py). No history-based method changes it: draws are independent.
* For several grids played on the same draw, the *expected* number of prizes is
  n * P(prize) whatever the grids. But grids that share numbers win or lose
  together. Disjoint grids spread the risk: P(at least one prize) is higher and
  the variance of the number of prizes is lower, for the same cost.
* Upper ranks are pari-mutuel: avoiding over-played combinations raises the
  expected *share* of a prize, never the probability of winning it.

`analyse_batch` measures these quantities for a concrete set of grids with a
seeded Monte-Carlo simulation of the official draw (deterministic for a given
set of grids), and compares them with independent random grids (exact formula).
"""
from __future__ import annotations

import hashlib
from typing import Any

import numpy as np

from ..games import Game
from .data import History

N_SIM = 200_000
PRIZE_WINDOW = 208  # draws (~2 years) used for the mean amount of each rank


def top_tier(game: Game) -> str:
    return game.tier_names[0]


def p_any_prize(game: Game) -> float:
    return float(sum(game.tier_probabilities().values()))


def prize_means(h: History, window: int = PRIZE_WINDOW) -> dict[str, float | None]:
    """Mean amount (EUR) paid per winning board for each rank, over recent draws.

    A draw counts for a rank as soon as the rank had a winner *anywhere* (all countries for
    EuroMillions): conditioning on a Belgian winner would favour draws where the rank was
    crowded, hence cheap. The mean (not the median) is what enters the expected value.
    The top rank is returned too but not used for the expected value (rollovers).
    """
    out: dict[str, list[float]] = {t: [] for t in h.game.tier_names}
    for did in h.ids[-window:]:
        for t, (winners, amount, w_all) in (h.tiers.get(int(did)) or {}).items():
            n = max(winners or 0, w_all or 0)
            if t in out and n and amount and amount > 0:
                out[t].append(amount / 100)
    return {t: (float(np.mean(v)) if v else None) for t, v in out.items()}


# Official jackpot cap (EuroMillions: EUR 250M). A break-even jackpot above it is never reached.
JACKPOT_CAP_EUR = {"euromillions": 250_000_000}


def expected_value(game: Game, means: dict[str, float | None]) -> dict[str, Any]:
    """Expected return of one board, excluding the jackpot, and break-even jackpot."""
    probs = game.tier_probabilities()
    top = top_tier(game)
    price = game.base_price_cents / 100
    ev_low = sum(probs[t] * (means.get(t) or 0.0) for t in probs if t != top)
    be = round((price - ev_low) / probs[top])
    cap = JACKPOT_CAP_EUR.get(game.key)
    return {
        "price_eur": price,
        "ev_excl_jackpot_eur": round(ev_low, 4),
        "return_excl_jackpot_pct": round(ev_low / price * 100, 1),
        # Jackpot needed (if not shared) for the board to be a fair bet.
        "break_even_jackpot_eur": be,
        "jackpot_cap_eur": cap,
        "break_even_reachable": cap is None or be <= cap,
        "jackpot_probability": probs[top],
    }


def _seed_for(grids: list[tuple[tuple[int, ...], tuple[int, ...] | None]]) -> int:
    key = repr(sorted(grids)).encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "little")


def _simulate_draws(rng: np.random.Generator, game: Game, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Uniform official draws: (n, H) main indicator, and (n, E) extra/bonus indicator."""
    m = game.main
    take = m.picks + (1 if game.has_bonus else 0)
    order = np.argsort(rng.random((n, m.size)), axis=1)[:, :take]
    main = np.zeros((n, m.size), dtype=np.int8)
    np.put_along_axis(main, order[:, : m.picks], 1, axis=1)
    if game.has_bonus:
        extra = np.zeros((n, m.size), dtype=np.int8)
        np.put_along_axis(extra, order[:, m.picks:], 1, axis=1)
        return main, extra
    e = game.extra
    assert e is not None
    oe = np.argsort(rng.random((n, e.size)), axis=1)[:, : e.picks]
    extra = np.zeros((n, e.size), dtype=np.int8)
    np.put_along_axis(extra, oe, 1, axis=1)
    return main, extra


def _tier_index(game: Game) -> np.ndarray:
    """Lookup table (main hits, extra hits) -> rank index, -1 if no prize."""
    names = game.tier_names
    n_extra = 2 if game.has_bonus else (game.extra.picks + 1 if game.extra else 1)
    lut = np.full((game.main.picks + 1, n_extra), -1, dtype=np.int16)
    for a in range(game.main.picks + 1):
        for b in range(n_extra):
            t = game.tier_name(a, b)
            if t:
                lut[a, b] = names.index(t)
    return lut


def analyse_batch(game: Game, grids: list[tuple[list[int], list[int] | None]],
                  means: dict[str, float | None] | None = None, n_sim: int = N_SIM) -> dict[str, Any]:
    """Coverage of a set of grids played on the same draw."""
    n = len(grids)
    m = game.main
    key = [(tuple(sorted(c)), None if e is None else tuple(sorted(e))) for c, e in grids]
    rng = np.random.default_rng(_seed_for(key))
    main, extra = _simulate_draws(rng, game, n_sim)
    G = np.zeros((m.size, n), dtype=np.int8)
    for j, (c, _e) in enumerate(grids):
        G[np.array(c) - m.low, j] = 1
    hits = main.astype(np.int16) @ G          # (n_sim, n)
    if game.has_bonus:
        xh = extra.astype(np.int16) @ G       # 1 if the grid holds the bonus
    else:
        assert game.extra is not None
        GE = np.zeros((game.extra.size, n), dtype=np.int8)
        for j, (_c, e) in enumerate(grids):
            GE[np.array(e) - game.extra.low, j] = 1
        xh = extra.astype(np.int16) @ GE
    tier = _tier_index(game)[hits, xh]        # (n_sim, n)
    won = tier >= 0
    n_won = won.sum(1)

    p1 = p_any_prize(game)
    p_any = float((n_won >= 1).mean())
    p_indep = 1 - (1 - p1) ** n
    # "Significant" prize: rank 3+ correct numbers (Lotto) / 3+ numbers (EuroMillions).
    big_names = [t for t in game.tier_names if int(t[0]) >= 3]
    big_idx = [game.tier_names.index(t) for t in big_names]
    probs = game.tier_probabilities()
    p_big1 = sum(probs[t] for t in big_names)
    p_big = float(np.isin(tier, big_idx).any(1).mean())

    nums = [x for c, _ in grids for x in c]
    out: dict[str, Any] = {
        "n_grids": n,
        "n_simulations": n_sim,
        "distinct_numbers": len(set(nums)),
        "max_shared_numbers": max((len(set(a) & set(b)) for i, (a, _) in enumerate(grids)
                                   for (b, _) in grids[i + 1:]), default=0),
        "p_prize_one_grid": p1,
        "expected_prizes": round(n * p1, 4),
        "p_at_least_one_prize": round(p_any, 4),
        "p_at_least_one_prize_independent": round(p_indep, 4),
        "p_at_least_one_big": round(p_big, 5),
        "p_at_least_one_big_independent": round(1 - (1 - p_big1) ** n, 5),
        "big_prize_label": "3 bons numéros ou plus",
        "std_prizes": round(float(n_won.std()), 4),
        "std_prizes_independent": round(float(np.sqrt(n * p1 * (1 - p1))), 4),
        "distribution_winning_grids": [round(float((n_won == i).mean()), 4) for i in range(n + 1)],
        "jackpot_probability_any": round(n / game.n_combinations, 12),
        "cost_eur": round(n * game.base_price_cents / 100, 2),
    }
    if means is not None:
        ev = expected_value(game, means)
        out["ev_excl_jackpot_eur"] = round(ev["ev_excl_jackpot_eur"] * n, 3)
        out["return_excl_jackpot_pct"] = ev["return_excl_jackpot_pct"]
        out["break_even_jackpot_eur"] = ev["break_even_jackpot_eur"]
        out["break_even_reachable"] = ev["break_even_reachable"]
    return out
