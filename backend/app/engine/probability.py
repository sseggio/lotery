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
import threading
from itertools import combinations
from math import comb
from typing import Any, Iterator

import numpy as np

from ..games import Game
from .data import History

N_SIM = 100_000
SIM_CHUNK = 20_000   # draws per chunk: peak memory stays around 10 MB per analysis
# At most 2 simulations at once (CPU / memory bound); the others get a 503 'busy' answer.
_SIM_SLOTS = threading.BoundedSemaphore(2)


class SimulationBusy(RuntimeError):
    pass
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


# ---- exact coverage of disjoint grids ------------------------------------------
def max_disjoint(game: Game) -> int:
    """Largest number of grids with pairwise disjoint numbers.

    For EuroMillions the stars do not need to be disjoint: with disjoint numbers, any set of
    *distinct* star pairs gives exactly the same chances (checked exactly by enumeration of
    the 66 star draws), so up to 10 grids (50 / 5) are possible.
    """
    return game.main.size // game.main.picks


def _compositions(total: int, caps: list[int]) -> Iterator[tuple[int, ...]]:
    """All (x_1..x_m) with 0 <= x_i <= caps[i] and sum = total."""
    if len(caps) == 1:
        if total <= caps[0]:
            yield (total,)
        return
    for x in range(min(total, caps[0]) + 1):
        for rest in _compositions(total - x, caps[1:]):
            yield (x,) + rest


def _hypergeom_split(size: int, picks: int, n: int) -> list[tuple[float, tuple[int, ...]]]:
    """Exact law of how a draw of `picks` among `size` falls into n disjoint groups of `picks` + the rest."""
    rest = size - n * picks
    caps = [picks] * n + [rest]
    total = comb(size, picks)
    out = []
    for x in _compositions(picks, caps):
        w = 1
        for xi, ci in zip(x, caps):
            w *= comb(ci, xi)
        if w:
            out.append((w / total, x))
    return out


def canonical_star_pairs(game: Game, n: int) -> list[tuple[int, ...]]:
    """n distinct star pairs (disjoint as long as possible); any distinct set has the same chances."""
    assert game.extra is not None
    e = game.extra
    disjoint = [tuple(range(e.low + e.picks * i, e.low + e.picks * (i + 1))) for i in range(e.size // e.picks)]
    others = [c for c in combinations(range(e.low, e.high + 1), e.picks) if c not in disjoint]
    return (disjoint + others)[:n]


def exact_disjoint(game: Game, n: int, star_sets: list[tuple[int, ...]] | None = None) -> dict[str, Any]:
    """Exact distribution of the number of winning grids for n grids with disjoint numbers.

    The main numbers follow a multivariate hypergeometric split over the n grids + the rest.
    Lotto: the bonus is uniform among the 39 non-drawn numbers. EuroMillions: every star
    draw (66 pairs) is enumerated against the grids' stars (`star_sets`, distinct pairs by
    default). By symmetry the result does not depend on which numbers the grids hold.
    """
    if not 1 <= n <= max_disjoint(game):
        raise ValueError("too many grids to be disjoint")
    k = game.main.picks
    lut = _tier_index(game)
    big = np.array([i for i, t in enumerate(game.tier_names) if int(t[0]) >= 3])
    split = _hypergeom_split(game.main.size, k, n)
    A = np.array([a for _, a in split], dtype=np.int64)        # (C, n + 1), last column = rest
    pr = np.array([p for p, _ in split])
    dist = np.zeros(n + 1)
    p_big = 0.0

    def add(weights: np.ndarray, tiers: np.ndarray) -> None:
        nonlocal p_big
        won = (tiers >= 0).sum(1)
        np.add.at(dist, won, weights)
        p_big += float(weights[np.isin(tiers, big).any(1)].sum())

    if game.has_bonus:
        others = game.main.size - k  # the bonus is uniform among the non-drawn numbers
        rest = game.main.size - n * k
        for g in range(n + 1):       # group holding the bonus (n = rest)
            cap = (k - A[:, g]) if g < n else (rest - A[:, n])
            w = pr * cap / others
            b = np.zeros((len(A), n), dtype=np.int64)
            if g < n:
                b[:, g] = 1
            add(w, lut[A[:, :n], b])
    else:
        assert game.extra is not None
        e = game.extra
        sets = star_sets or canonical_star_pairs(game, n)
        draws = list(combinations(range(e.low, e.high + 1), e.picks))
        for d in draws:
            b = np.array([len(set(d) & set(x)) for x in sets], dtype=np.int64)
            add(pr / len(draws), lut[A[:, :n], np.broadcast_to(b, (len(A), n))])
    idx = np.arange(n + 1)
    mean = float((idx * dist).sum())
    var = float((idx ** 2 * dist).sum()) - mean ** 2
    return {"distribution": [float(x) for x in dist], "p_at_least_one": float(1 - dist[0]), "p_big": p_big,
            "std": float(np.sqrt(max(var, 0.0))), "mean": mean}


def coverage_curve(game: Game) -> list[dict[str, Any]]:
    """P(at least one prize) for 1..max disjoint grids, vs the same number of random grids."""
    p1 = p_any_prize(game)
    out = []
    for n in range(1, max_disjoint(game) + 1):
        ex = exact_disjoint(game, n)
        out.append({"n_grids": n, "cost_eur": round(n * game.base_price_cents / 100, 2),
                    "p_at_least_one_prize": ex["p_at_least_one"],
                    "p_at_least_one_prize_independent": 1 - (1 - p1) ** n,
                    "p_at_least_one_big": ex["p_big"]})
    return out


def is_disjoint(grids: list[tuple[list[int], list[int] | None]]) -> bool:
    """Numbers pairwise disjoint (and, with stars, star sets pairwise distinct)."""
    nums = [x for c, _ in grids for x in c]
    if len(nums) != len(set(nums)):
        return False
    stars = [tuple(sorted(e)) for _, e in grids if e]
    return len(stars) == len(set(stars))


def _seed_for(grids: list[tuple[tuple[int, ...], tuple[int, ...] | None]]) -> int:
    key = repr(sorted(grids)).encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "little")


def _simulate_draws(rng: np.random.Generator, game: Game, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Uniform official draws: (n, H) main indicator, and (n, E) extra/bonus indicator."""
    m = game.main
    take = m.picks + (1 if game.has_bonus else 0)
    # argpartition on float32 keys gives a uniform random `take`-subset; sorting those keys
    # orders it uniformly, so the last one (the bonus) is uniform among the non-drawn numbers.
    keys = rng.random((n, m.size), dtype=np.float32)
    part = np.argpartition(keys, take - 1, axis=1)[:, :take]
    order = np.take_along_axis(part, np.argsort(np.take_along_axis(keys, part, 1), axis=1), 1)
    main = np.zeros((n, m.size), dtype=np.int8)
    np.put_along_axis(main, order[:, : m.picks], 1, axis=1)
    if game.has_bonus:
        extra = np.zeros((n, m.size), dtype=np.int8)
        np.put_along_axis(extra, order[:, m.picks:], 1, axis=1)
        return main, extra
    e = game.extra
    assert e is not None
    oe = np.argpartition(rng.random((n, e.size), dtype=np.float32), e.picks - 1, axis=1)[:, : e.picks]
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
    p1 = p_any_prize(game)
    probs = game.tier_probabilities()
    big_names = [t for t in game.tier_names if int(t[0]) >= 3]
    p_big1 = sum(probs[t] for t in big_names)
    if is_disjoint(grids) and n <= max_disjoint(game):
        ex = exact_disjoint(game, n, [tuple(sorted(e)) for _, e in grids] if game.extra else None)
        stats = {"method": "exact", "p_any": ex["p_at_least_one"], "p_big": ex["p_big"],
                 "std": ex["std"], "dist": ex["distribution"]}
    else:
        stats = _simulate_batch(game, grids, n_sim, big_names)
    nums = [x for c, _ in grids for x in c]
    optimal = exact_disjoint(game, n)["p_at_least_one"] if n <= max_disjoint(game) else None
    out: dict[str, Any] = {
        "n_grids": n,
        "method": stats["method"],
        "n_simulations": n_sim if stats["method"] == "simulation" else 0,
        "distinct_numbers": len(set(nums)),
        "max_shared_numbers": max((len(set(a) & set(b)) for i, (a, _) in enumerate(grids)
                                   for (b, _) in grids[i + 1:]), default=0),
        "p_prize_one_grid": p1,
        "expected_prizes": round(n * p1, 4),
        "p_at_least_one_prize": round(stats["p_any"], 5),
        "p_at_least_one_prize_independent": round(1 - (1 - p1) ** n, 5),
        "p_at_least_one_prize_optimal": None if optimal is None else round(optimal, 5),
        "p_at_least_one_big": round(stats["p_big"], 5),
        "p_at_least_one_big_independent": round(1 - (1 - p_big1) ** n, 5),
        "big_prize_label": "3 bons numéros ou plus",
        "std_prizes": round(stats["std"], 4),
        "std_prizes_independent": round(float(np.sqrt(n * p1 * (1 - p1))), 4),
        "distribution_winning_grids": [round(float(x), 5) for x in stats["dist"]],
        "jackpot_probability_any": n / game.n_combinations,
        "cost_eur": round(n * game.base_price_cents / 100, 2),
    }
    if means is not None:
        ev = expected_value(game, means)
        out["ev_excl_jackpot_eur"] = round(ev["ev_excl_jackpot_eur"] * n, 3)
        out["return_excl_jackpot_pct"] = ev["return_excl_jackpot_pct"]
        out["break_even_jackpot_eur"] = ev["break_even_jackpot_eur"]
        out["break_even_reachable"] = ev["break_even_reachable"]
    return out


def _simulate_batch(game: Game, grids: list[tuple[list[int], list[int] | None]], n_sim: int,
                    big_names: list[str]) -> dict[str, Any]:
    """Seeded Monte-Carlo estimate for grids that share numbers (no closed form used).

    Computed in chunks (bounded memory) and at most two at a time (bounded CPU).
    """
    if not _SIM_SLOTS.acquire(blocking=False):
        raise SimulationBusy("simulation slots busy")
    try:
        return _simulate_chunks(game, grids, n_sim, big_names)
    finally:
        _SIM_SLOTS.release()


def _simulate_chunks(game: Game, grids: list[tuple[list[int], list[int] | None]], n_sim: int,
                     big_names: list[str]) -> dict[str, Any]:
    n = len(grids)
    m = game.main
    key = [(tuple(sorted(c)), None if e is None else tuple(sorted(e))) for c, e in grids]
    rng = np.random.default_rng(_seed_for(key))
    G = np.zeros((m.size, n), dtype=np.int16)
    for j, (c, _e) in enumerate(grids):
        G[np.array(c) - m.low, j] = 1
    GE = None
    if not game.has_bonus:
        assert game.extra is not None
        GE = np.zeros((game.extra.size, n), dtype=np.int16)
        for j, (_c, e) in enumerate(grids):
            GE[np.array(e) - game.extra.low, j] = 1
    lut = _tier_index(game)
    big_idx = np.array([game.tier_names.index(t) for t in big_names])
    hist = np.zeros(n + 1, dtype=np.int64)
    big = 0
    done = 0
    while done < n_sim:
        size = min(SIM_CHUNK, n_sim - done)
        main, extra = _simulate_draws(rng, game, size)
        hits = main.astype(np.int16) @ G
        xh = extra.astype(np.int16) @ (G if GE is None else GE)
        tier = lut[hits, xh]
        hist += np.bincount((tier >= 0).sum(1), minlength=n + 1)
        big += int(np.isin(tier, big_idx).any(1).sum())
        done += size
    dist = hist / n_sim
    idx = np.arange(n + 1)
    mean = float((idx * dist).sum())
    std = float(np.sqrt(max(float((idx ** 2 * dist).sum()) - mean ** 2, 0.0)))
    return {"method": "simulation", "p_any": float(1 - dist[0]), "p_big": big / n_sim, "std": std,
            "dist": [float(x) for x in dist]}
