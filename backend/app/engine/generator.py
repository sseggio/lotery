"""Grid generation: uniform randomness, coverage, and a bounded anti-sharing filter.

Why the previous generator was wrong
------------------------------------
It *maximised* history-based percentiles (frequency, trend) and then picked
among the top 1 % of candidates. Since those indicators only change once per
draw, the same "hot" numbers came back in most grids (one number was in 76 %
of the "frequency" grids instead of 13 %), and some numbers never appeared.
Worse, the objective it maximised has no predictive value: draws are
independent and every combination has the same probability.

What the generator does now (see docs/CADRAGE.md, "Probabilités")
-----------------------------------------------------------------
1. **Uniform randomness** — every grid is drawn uniformly at random with a
   cryptographically seeded generator. No number is favoured because of its
   past frequency.
2. **Coverage** — the 4 grids of a series never share a number (Lotto: 24
   distinct numbers out of 45; EuroMillions: 20 numbers and 8 stars). The
   expected number of prizes is unchanged, but P(at least one prize) is higher
   and the risk is spread (see probability.py).
3. **Anti-sharing filter** — combinations among the `excluded` share estimated
   to be the *most played* (dates <= 31, sequences, slip patterns, last draw...)
   are rejected; the grid is uniform among the others. This only raises the
   expected share of a prize. The filter is deliberately bounded (30 % max):
   chasing the least popular combinations concentrates the grids on a few
   numbers for a gain of a few percent, on a noisy estimate.

History-based strategies (frequency, trend, overdue) are kept only as
*controls* in the backtest, where they are sampled with a mild tilt.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..games import Game
from . import popularity
from .data import History
from .features import consecutive_pairs, max_consecutive_run
from .strategies import Indicators, combo_scores, compute_indicators, number_vector


@dataclass(frozen=True)
class Strategy:
    key: str
    label: str
    objective: str | None   # history indicator used to tilt sampling (controls only)
    description: str


STRATEGIES: dict[str, Strategy] = {s.key: s for s in (
    Strategy("couverture", "Hasard couvrant", None,
             "Tirage uniforme (graine cryptographique), sans numéro commun aux autres grilles de la série, "
             "hors des combinaisons estimées les plus jouées."),
    Strategy("aleatoire", "Aléatoire uniforme (référence)", None,
             "Tirage parfaitement aléatoire et indépendant : base de comparaison de toutes les méthodes."),
    Strategy("frequence", "Numéros fréquents (témoin)", "freq",
             "Favorise les numéros sortis plus souvent sur ~1 an. Témoin : le passé ne prédit pas le tirage suivant."),
    Strategy("tendance", "Tendance récente (témoin)", "recent",
             "Favorise les numéros sortis récemment (moyenne mobile). Témoin : « numéros chauds » = illusion."),
    Strategy("retard", "Numéros en retard (témoin)", "overdue",
             "Favorise les numéros absents depuis longtemps. Témoin : l'idée qu'ils « doivent » sortir est une illusion."),
)}

SLOTS = ("couverture",) * 4
BACKTEST_STRATEGIES = ("aleatoire", "couverture", "frequence", "tendance", "retard")
# Legacy keys of grids generated before this version (kept readable in the history).
LEGACY_LABELS = {"hybride": "Hybride (ancienne version)", "anti_partage": "Anti-partage (ancienne version)"}

EXCLUDE_MAX = 0.30
CONTROL_TILT = 0.6


def excluded_fraction(balance: float) -> float:
    """Share of the most played combinations rejected, from the user setting.

    balance = 1 -> pure uniform randomness (0 %), 0.5 -> 10 %, 0 -> 30 %.
    """
    b = float(np.clip(balance, 0.0, 1.0))
    return round(EXCLUDE_MAX * (1.0 - b) ** 1.585, 4)


def _uniform_subsets(rng: np.random.Generator, allowed: np.ndarray, k: int, m: int) -> np.ndarray:
    """m uniform k-subsets of `allowed` (sorted rows)."""
    idx = np.argpartition(rng.random((m, len(allowed))), k - 1, axis=1)[:, :k]
    return np.sort(allowed[idx], axis=1).astype(np.int16)


def _tilted_subsets(rng: np.random.Generator, logits: np.ndarray, k: int, m: int, low: int) -> np.ndarray:
    """m k-subsets sampled with probability ~ softmax(logits) without replacement (Gumbel top-k)."""
    g = rng.gumbel(size=(m, len(logits))) + logits[None, :]
    idx = np.argpartition(-g, k - 1, axis=1)[:, :k]
    return (np.sort(idx, axis=1) + low).astype(np.int16)


class Engine:
    """Everything needed to generate and describe grids at a given point in time."""

    def __init__(self, h: History, model: popularity.PopularityModel | None = None,
                 ref_size: int = 20000, seed: int = 0) -> None:
        self.h = h
        self.game: Game = h.game
        self.ind: Indicators = compute_indicators(h)
        self.model = model or popularity.fit(h)
        rng = np.random.default_rng(seed)
        g = self.game
        ref_c = popularity.random_combinations(rng, g.main.size, g.main.picks, ref_size) + g.main.low - 1
        ref_e = None
        if g.extra:
            ref_e = popularity.random_combinations(rng, g.extra.size, g.extra.picks, ref_size) + g.extra.low - 1
        ref = combo_scores(self.ind, ref_c, ref_e)
        self.ref_sorted = {k: np.sort(v) for k, v in ref.items()}

    # ---- scoring (descriptive only) -------------------------------------
    def percentile(self, objective: str, raw: np.ndarray) -> np.ndarray:
        ref = self.ref_sorted[objective]
        return 100.0 * np.searchsorted(ref, raw, side="right") / len(ref)

    def score(self, c: np.ndarray, e: np.ndarray | None) -> dict[str, np.ndarray]:
        raw = combo_scores(self.ind, c, e)
        out = {f"pct_{k}": self.percentile(k, v) for k, v in raw.items()}
        lp = self.model.log_popularity(c, e)
        out["logpop"] = lp
        out["anti"] = self.model.anti_score(lp)
        return out

    def popularity_threshold(self, excluded: float) -> float:
        """Log-popularity above which a combination is among the `excluded` most played."""
        if excluded <= 0:
            return float("inf")
        assert self.model.ref_logpop is not None
        return float(np.quantile(self.model.ref_logpop, 1.0 - excluded))

    # ---- sampling -------------------------------------------------------
    def sample(self, rng: np.random.Generator, excluded: float, avoid: set[int] | None = None,
               avoid_extra: set[int] | None = None, batch: int = 64) -> tuple[np.ndarray, np.ndarray | None]:
        """One grid, uniform among combinations outside `avoid` and below the popularity threshold."""
        g = self.game
        allowed = np.array([n for n in range(g.main.low, g.main.high + 1) if n not in (avoid or set())])
        if len(allowed) < g.main.picks:
            allowed = np.arange(g.main.low, g.main.high + 1)
        allowed_e = None
        if g.extra:
            allowed_e = np.array([n for n in range(g.extra.low, g.extra.high + 1) if n not in (avoid_extra or set())])
            if len(allowed_e) < g.extra.picks:
                allowed_e = np.arange(g.extra.low, g.extra.high + 1)
        thr = self.popularity_threshold(excluded)
        for _ in range(200):
            c = _uniform_subsets(rng, allowed, g.main.picks, batch)
            e = _uniform_subsets(rng, allowed_e, g.extra.picks, batch) if allowed_e is not None else None
            ok = np.flatnonzero(self.model.log_popularity(c, e) <= thr)
            if len(ok):
                i = int(ok[0])
                return c[i], None if e is None else e[i]
        return c[0], None if e is None else e[0]  # pragma: no cover - acceptance is >= 70 %

    def sample_series(self, rng: np.random.Generator, excluded: float, n: int, batch: int = 64
                      ) -> list[tuple[np.ndarray, np.ndarray | None]]:
        """n disjoint grids drawn *jointly*: a random partition, accepted only if every grid passes the filter.

        Drawing the grids one after the other would bias the last ones (fewer numbers left, so more
        rejections of the "unpopular" numbers already used); joint rejection keeps the series
        exchangeable: grid 1 and grid 4 follow the same distribution.
        """
        g = self.game
        k, H = g.main.picks, g.main.size
        thr = self.popularity_threshold(excluded)
        for _ in range(500):
            perm = np.argsort(rng.random((batch, H)), axis=1)[:, : n * k] + g.main.low
            c = np.sort(perm.reshape(batch * n, k), axis=1).astype(np.int16)
            e = None
            if g.extra:
                ke, E = g.extra.picks, g.extra.size
                pe = np.argsort(rng.random((batch, E)), axis=1)[:, : n * ke] + g.extra.low
                e = np.sort(pe.reshape(batch * n, ke), axis=1).astype(np.int16)
            ok = (self.model.log_popularity(c, e) <= thr).reshape(batch, n).all(1)
            hit = np.flatnonzero(ok)
            if len(hit):
                b = int(hit[0])
                return [(c[b * n + j], None if e is None else e[b * n + j]) for j in range(n)]
        # pragma: no cover - joint acceptance is >= ~20 % at the strongest setting
        return [self.sample(rng, excluded) for _ in range(n)]

    def sample_control(self, rng: np.random.Generator, strategy: Strategy, n: int
                       ) -> tuple[np.ndarray, np.ndarray | None]:
        """n grids for a backtest control: uniform, or mildly tilted by a history indicator."""
        g = self.game
        if strategy.objective is None:
            c = _uniform_subsets(rng, np.arange(g.main.low, g.main.high + 1), g.main.picks, n)
            e = _uniform_subsets(rng, np.arange(g.extra.low, g.extra.high + 1), g.extra.picks, n) if g.extra else None
            return c, e
        c = _tilted_subsets(rng, CONTROL_TILT * number_vector(self.ind.main, strategy.objective),
                            g.main.picks, n, g.main.low)
        e = None
        if g.extra and self.ind.extra is not None:
            e = _tilted_subsets(rng, CONTROL_TILT * number_vector(self.ind.extra, strategy.objective),
                                g.extra.picks, n, g.extra.low)
        return c, e

    def pick_many(self, rng: np.random.Generator, strategy: Strategy, balance: float, n: int,
                  m: int = 0) -> list[dict[str, Any]]:
        """n grids for the backtest. "couverture" grids come in disjoint series of 4."""
        if strategy.key == "couverture":
            excl = excluded_fraction(balance)
            rows: list[tuple[np.ndarray, np.ndarray | None]] = []
            while len(rows) < n:
                rows.extend(self.sample_series(rng, excl, len(SLOTS)))
            rows = rows[:n]
            c = np.vstack([r[0] for r in rows])
            e = None if rows[0][1] is None else np.vstack([r[1] for r in rows])
        else:
            c, e = self.sample_control(rng, strategy, n)
        lp = self.model.log_popularity(c, e)
        anti = self.model.anti_score(lp)
        share = self.model.expected_share(lp)
        return [{
            "numbers": [int(x) for x in c[i]],
            "extras": None if e is None else [int(x) for x in e[i]],
            "anti_score": float(anti[i]),
            "expected_share": float(share[i]),
        } for i in range(len(c))]

    # ---- one grid of a series -------------------------------------------
    def pick(self, rng: np.random.Generator, balance: float, others: list[tuple[list[int], list[int] | None]]
             ) -> dict[str, Any]:
        excl = excluded_fraction(balance)
        avoid = {int(x) for c, _ in others for x in c}
        avoid_e = {int(x) for _, e in others for x in (e or [])}
        c, e = self.sample(rng, excl, avoid, avoid_e)
        s = self.score(c.reshape(1, -1), None if e is None else e.reshape(1, -1))
        overlap = max((len(set(c.tolist()) & set(o)) for o, _ in others), default=0)
        return self.result(STRATEGIES["couverture"], balance, c, e, s, overlap, excl)

    def result(self, strategy: Strategy, balance: float, c: np.ndarray, e: np.ndarray | None,
               s: dict[str, np.ndarray], overlap: int, excluded: float | None) -> dict[str, Any]:
        anti = float(s["anti"][0])
        return {
            "strategy": strategy.key,
            "numbers": [int(x) for x in c],
            "extras": None if e is None else [int(x) for x in e],
            # Kept for the storage schema: descriptive agreement with past frequencies.
            # It is NOT a quality score and is not shown as one.
            "stat_score": round(float(s["pct_composite"][0]), 1),
            "anti_score": round(anti, 1),
            "global_score": round(anti, 1),
            "details": self.explain(strategy, c, e, s, overlap, excluded),
        }

    # ---- explanation ----------------------------------------------------
    def explain(self, strategy: Strategy, c: np.ndarray, e: np.ndarray | None,
                s: dict[str, np.ndarray], overlap: int, excluded: float | None) -> dict[str, Any]:
        g = self.game
        m = self.ind.main
        H, k = g.main.size, g.main.picks
        rank_freq = (-m.counts).argsort().argsort() + 1  # 1 = most frequent
        rank_recent = (-m.recent).argsort().argsort() + 1
        ci = c - g.main.low
        c2 = c.reshape(1, -1)
        pop = self.model.explain(c, e)
        nums = [{
            "number": int(n),
            "count": int(m.counts[i]),
            "freq_rank": int(rank_freq[i]),
            "recent_rank": int(rank_recent[i]),
            "gap": int(m.gap[i]),
            "popularity": pop["number_effects"].get(int(n)),
        } for n, i in zip(c, ci)]
        odd = int((c % 2 == 1).sum())
        low = int((c <= H // 2).sum())
        decades: dict[str, int] = {}
        for n in c:
            lo = (int(n) // 10) * 10
            label = f"{max(lo, 1)}-{min(lo + 9, H)}"
            decades[label] = decades.get(label, 0) + 1

        def pl(n: int, word: str) -> str:
            return f"{n} {word}{'s' if n > 1 else ''}"

        def fr(x: float) -> str:
            return f"{x:.2f}".replace(".", ",")

        reasons = []
        if excluded is not None:
            if excluded > 0:
                reasons.append(f"Tirée au hasard parmi les combinaisons hors des {excluded * 100:.0f} % estimées "
                               "les plus jouées")
            else:
                reasons.append("Tirée parfaitement au hasard (aucun filtre)")
            reasons.append("Aucun numéro en commun avec les autres grilles de la série" if overlap == 0
                           else f"Partage {pl(overlap, 'numéro')} avec une autre grille de la série")
        reasons.append(f"Jackpot : 1 chance sur {g.n_combinations:,}".replace(",", " ") + ", comme toute grille")
        high31 = int((c > 31).sum())
        reasons.append(f"{pl(high31, 'numéro')} > 31, hors de la plage des dates de naissance" if high31
                       else "Tous les numéros ≤ 31 : combinaison de type « dates », souvent jouée")
        run = int(max_consecutive_run(c2)[0])
        reasons.append("Aucun numéro consécutif" if run == 1 else f"Plus longue suite : {run} numéros consécutifs")
        reasons.append(f"Popularité estimée ×{fr(pop['relative_popularity'])} par rapport à une grille moyenne")
        if pop["patterns"]:
            reasons.append("Motifs repérés : " + ", ".join(pop["patterns"]))
        return {
            "strategy_label": strategy.label,
            "strategy_description": strategy.description,
            "excluded_pct": None if excluded is None else round(excluded * 100, 1),
            "alpha": 0.0,  # legacy field (old stat/anti weighting), no longer used
            "scores": {
                "frequence": round(float(s["pct_freq"][0]), 1),
                "tendance": round(float(s["pct_recent"][0]), 1),
                "paires": round(float(s["pct_pairs"][0]), 1),
                "retard": round(float(s["pct_overdue"][0]), 1),
                "composite": round(float(s["pct_composite"][0]), 1),
            },
            "numbers": nums,
            "extras": None if e is None else [{"number": int(x)} for x in e],
            "structure": {
                "sum": int(c.sum()), "odd": odd, "even": k - odd, "low": low, "high": k - low,
                "decades": decades, "max_run": run, "consecutive_pairs": int(consecutive_pairs(c2)[0]),
                "le31": int((c <= 31).sum()),
            },
            "popularity": pop,
            "reasons": reasons,
        }


def generate_grids(engine: Engine, balance: float, seed: int | None = None,
                   slots: tuple[str, ...] = SLOTS,
                   existing: dict[int, tuple[list[int], list[int] | None]] | None = None,
                   only_slot: int | None = None) -> dict[int, dict[str, Any]]:
    """Generate a series of 4 disjoint grids (or a single slot, disjoint from the others)."""
    rng = np.random.default_rng(seed)
    out: dict[int, dict[str, Any]] = {}
    if only_slot is not None:
        others = [v for s, v in (existing or {}).items() if s != only_slot]
        out[only_slot] = engine.pick(rng, balance, others)
        return out
    series = engine.sample_series(rng, excluded_fraction(balance), len(slots))
    for i, (c, e) in enumerate(series, start=1):
        s = engine.score(c.reshape(1, -1), None if e is None else e.reshape(1, -1))
        out[i] = engine.result(STRATEGIES["couverture"], balance, c, e, s, 0, excluded_fraction(balance))
    return out
