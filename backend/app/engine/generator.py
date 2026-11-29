"""Grid generation: the series with the best chances for its cost.

What can be optimised
---------------------
Every combination has exactly the same probability of being drawn, and draws
are independent: no history-based method (frequency, trend, overdue numbers)
predicts the next draw. The one lever on the player's chances is the
*structure of a series*: the expected number of prizes is n * P(prize) whatever
the grids, but grids that share numbers win and lose together. Pairwise
disjoint grids maximise P(at least one prize) for a given number of grids
(Lotto, 4 grids: 36.06 % vs 32.55 % for random grids; see probability.py,
computed exactly).

What the generator does
-----------------------
A series of n grids (1 to the maximum that can be disjoint: 7 for Lotto, 6 for
EuroMillions) is a uniformly random partition: a random permutation of the
numbers (and of the stars) cut into n grids, from a cryptographically seeded
generator. Every number has the same chance to be in a series, every grid
position follows the same law, and any disjoint series has the same exact
chances, so there is nothing else to optimise.

History-based strategies (frequency, trend, overdue) are kept only as
*controls* in the backtest, where they are sampled with a mild tilt.

The first version maximised past frequencies and returned the same numbers in
most grids (number 4 in 76 % of the "frequency" grids); see docs/CADRAGE.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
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
             "Partition aléatoire uniforme (graine cryptographique) : aucune grille ne partage de numéro "
             "avec une autre, ce qui maximise la probabilité d'au moins un gain pour le même prix."),
    Strategy("aleatoire", "Aléatoire uniforme (référence)", None,
             "Tirage parfaitement aléatoire et indépendant : base de comparaison de toutes les méthodes."),
    Strategy("frequence", "Numéros fréquents (témoin)", "freq",
             "Favorise les numéros sortis plus souvent sur ~1 an. Témoin : le passé ne prédit pas le tirage suivant."),
    Strategy("tendance", "Tendance récente (témoin)", "recent",
             "Favorise les numéros sortis récemment (moyenne mobile). Témoin : « numéros chauds » = illusion."),
    Strategy("retard", "Numéros en retard (témoin)", "overdue",
             "Favorise les numéros absents depuis longtemps. Témoin : l'idée qu'ils « doivent » sortir est une illusion."),
)}

DEFAULT_GRIDS = 4
SLOTS = ("couverture",) * DEFAULT_GRIDS  # default series (kept for callers that need the slot list)
BACKTEST_STRATEGIES = ("aleatoire", "couverture", "frequence", "tendance", "retard")
# Legacy keys of grids generated before this version (kept readable in the history).
LEGACY_LABELS = {"hybride": "Hybride (ancienne version)", "anti_partage": "Anti-partage (ancienne version)"}

CONTROL_TILT = 0.6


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

    # ---- sampling -------------------------------------------------------
    def max_grids(self) -> int:
        return self.game.main.size // self.game.main.picks

    def sample(self, rng: np.random.Generator, avoid: set[int] | None = None,
               avoid_extra: list[list[int]] | None = None) -> tuple[np.ndarray, np.ndarray | None]:
        """One grid, uniform among the numbers not used by the other grids (and a new star pair)."""
        g = self.game
        allowed = np.array([n for n in range(g.main.low, g.main.high + 1) if n not in (avoid or set())])
        if len(allowed) < g.main.picks:
            allowed = np.arange(g.main.low, g.main.high + 1)
        c = _uniform_subsets(rng, allowed, g.main.picks, 1)[0]
        e = None
        if g.extra:
            # Stars: any pair not already used by another grid (distinct pairs = best chances).
            taken = {tuple(sorted(x)) for x in (avoid_extra or [])}
            pairs = [p for p in combinations(range(g.extra.low, g.extra.high + 1), g.extra.picks) if p not in taken]
            e = np.array(pairs[int(rng.integers(len(pairs)))], dtype=np.int16)
        return c, e

    def sample_series(self, rng: np.random.Generator, n: int) -> list[tuple[np.ndarray, np.ndarray | None]]:
        """n pairwise disjoint grids: a uniformly random partition (permutation cut into n grids)."""
        g = self.game
        if not 1 <= n <= self.max_grids():
            raise ValueError(f"1 to {self.max_grids()} grids")
        perm = rng.permutation(np.arange(g.main.low, g.main.high + 1))[: n * g.main.picks]
        mains = np.sort(perm.reshape(n, g.main.picks), axis=1).astype(np.int16)
        extras = None
        if g.extra:
            # n distinct star pairs, uniformly among all sets of n distinct pairs.
            pairs = list(combinations(range(g.extra.low, g.extra.high + 1), g.extra.picks))
            pick = rng.choice(len(pairs), size=n, replace=False)
            extras = np.array([pairs[i] for i in pick], dtype=np.int16)
        return [(mains[i], None if extras is None else extras[i]) for i in range(n)]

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

    def pick_many(self, rng: np.random.Generator, strategy: Strategy, n: int) -> list[dict[str, Any]]:
        """n grids for the backtest. "couverture" grids come in disjoint series of 4."""
        if strategy.key == "couverture":
            rows: list[tuple[np.ndarray, np.ndarray | None]] = []
            while len(rows) < n:  # largest disjoint series first (e.g. 10 Lotto grids = 7 + 3)
                rows.extend(self.sample_series(rng, min(self.max_grids(), n - len(rows))))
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
    def pick(self, rng: np.random.Generator, others: list[tuple[list[int], list[int] | None]]) -> dict[str, Any]:
        """One grid of an existing series, disjoint from the other grids."""
        avoid = {int(x) for c, _ in others for x in c}
        avoid_e = [list(e) for _, e in others if e]
        c, e = self.sample(rng, avoid, avoid_e)
        overlap = max((len(set(c.tolist()) & set(o)) for o, _ in others), default=0)
        return self.describe(STRATEGIES["couverture"], c, e, overlap)

    def describe(self, strategy: Strategy, c: np.ndarray, e: np.ndarray | None, overlap: int = 0,
                 generated: bool = True) -> dict[str, Any]:
        s = self.score(c.reshape(1, -1), None if e is None else e.reshape(1, -1))
        return self.result(strategy, c, e, s, overlap, generated)

    def result(self, strategy: Strategy, c: np.ndarray, e: np.ndarray | None,
               s: dict[str, np.ndarray], overlap: int, generated: bool) -> dict[str, Any]:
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
            "details": self.explain(strategy, c, e, s, overlap, generated),
        }

    # ---- explanation ----------------------------------------------------
    def explain(self, strategy: Strategy, c: np.ndarray, e: np.ndarray | None,
                s: dict[str, np.ndarray], overlap: int, generated: bool) -> dict[str, Any]:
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
        if generated:
            reasons.append("Tirée au hasard (graine cryptographique) : aucun numéro n'est favorisé par son passé")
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


def generate_grids(engine: Engine, seed: int | None = None, n_grids: int = DEFAULT_GRIDS,
                   existing: dict[int, tuple[list[int], list[int] | None]] | None = None,
                   only_slot: int | None = None) -> dict[int, dict[str, Any]]:
    """Generate a series of n disjoint grids (or a single slot, disjoint from the others)."""
    rng = np.random.default_rng(seed)
    if only_slot is not None:
        others = [v for s, v in (existing or {}).items() if s != only_slot]
        return {only_slot: engine.pick(rng, others)}
    series = engine.sample_series(rng, n_grids)
    return {i: engine.describe(STRATEGIES["couverture"], c, e) for i, (c, e) in enumerate(series, start=1)}
