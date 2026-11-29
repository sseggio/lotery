# Project scoping — Smart grid generator, Belgian National Lottery

> Reference document: rules, architecture, data sources, statistical methods,
> evaluation, UX. The figures cited come from real runs on official data
> (sync of 20/11/2026).

---

## 1. Games covered and official rules

The Loterie Nationale operates 9 draw games (seen on its API: Lotto, Extra Lotto,
EuroMillions, EuroDreams, Viking Lotto, Joker+, Keno, Pick3, Flash 5). Version 1 covers
the two games where grid choice and jackpot sharing matter most:

| | **Lotto** | **EuroMillions** |
|---|---|---|
| Player choice | 6 distinct numbers out of 45 | 5 numbers out of 50 + 2 stars out of 12 |
| Draw | 6 numbers + **1 bonus number** drawn from the **same drum** | 5 numbers + 2 stars |
| Bonus | not chosen by the player; it upgrades certain ranks | — |
| Ranks | 6, 5+1, 5, 4+1, 4, 3+1, 3, 2+1, 1+1 | 13 ranks, from 5+2 to 2+0 |
| Draws | Wednesday and Saturday evening | Tuesday and Friday evening (9 countries) |
| Board price | €1.50 | €2.50 |
| Combinations | 8,145,060 | 139,838,160 |

These rules are encoded in `backend/app/games.py`. At every sync they are checked against the
`gameRuleSet` returned by the official API: if the range changes (e.g. 45 → 49), the draw is
**rejected** rather than stored inconsistently. The exact probabilities of each rank are computed
(hypergeometric law) and tested (`P(6) = 1/8,145,060`, `P(5+1) = 6/8,145,060`).

Add-on games (Joker+, Lucky Lotto, My Bonus) are ignored.

## 2. Data sources

**No public API is documented.** Two official sources were identified and verified:

1. **Results API used by the official site**
   `https://apim.prd.natlot.be/api/v4/draw-games/draws?status=PAYABLE&game-names=Lotto&date-from=…&date-to=…`
   - final results (`PAYABLE`), numbers, bonus/stars;
   - **number of Belgian winners and amount per rank**, plus all-country winners for EuroMillions;
   - sales of each draw (available since mid-2022);
   - history available at least since 2012.
2. **Official statistics file** (xlsx, updated monthly) at
   `loterie-nationale.be/nos-jeux/lotto/resultats-tirage/statistiques`, "Résultats" sheet: every draw since 1978.

**Reliability strategy**
- The API is the primary source (real time, ranks and winners).
- Every Lotto draw is **cross-checked** against the xlsx file. Result: **1,131 draws confirmed, 0 discrepancies**.
  The most recent draws remain "API only" until the next monthly publication.
- The raw JSON of each response is kept (`draws.raw`) for audit. Derived data can be rebuilt
  without a new network call (`repair_tiers_from_raw`).
- **Nothing is ever invented.** A draw that does not follow the rules (count, range, duplicates,
  bonus among the numbers, non-final status) is rejected and logged.

**Synchronisation**
- Initial backfill from `HISTORY_START_YEAR` (2016 by default, about 1,100 draws per game).
- Then incremental sync from the last known draw, with a 2-day safety margin.
  Duplicates are impossible thanks to the `(game, draw_id)` primary key.
- Automatic schedule: about 1 h and 3 h after each draw, plus a daily catch-up.
- "Actualiser les tirages" button, limited to one call per minute so the official server is not hammered.
- Every attempt is logged (`sync_log`). Errors (source unavailable, HTTP code, invalid JSON) are shown
  in the UI without deleting existing data.

## 3. Technical architecture

```
                ┌──────────────────────── Docker container (non-root, read-only) ──────────────┐
 loterie-       │  ingest/            engine/                      services.py      main.py     │
 nationale.be ──┼─► natlot.py   ─►  data.py  stats.py           (use cases,  ─►  FastAPI /api ─┼─► React SPA
 (API + xlsx)   │   xlsx_verify      strategies.py popularity.py   engine cache)    + static     │   (Vite, Tailwind,
                │   sync.py          generator.py  backtest.py                                    │    Recharts)
                │        │                                                                       │
                │        └──────► db.py (SQLite, /data volume) ◄──────────────────────────────── │
                └──────────────────────────────────────────────────────────────────────────────┘
```

- **Backend**: Python 3.12, FastAPI, NumPy/SciPy (vectorised computation: tens of thousands of
  combinations are scored in a few milliseconds), SQLite (a single file, enough for a few thousand
  draws, backed up by copying the volume), APScheduler.
- **Frontend**: React 18 + TypeScript, Tailwind (light/dark tokens), Recharts, React Router.
- **Strict separation**: retrieval (`ingest/`) → storage (`db.py`) → statistics engine
  (`engine/`, pure functions with no I/O, unit-tested) → use cases (`services.py`) → HTTP (`main.py`).
- **Deployment**: a single image (multi-stage build), `docker compose up -d`, port bound to
  `127.0.0.1` behind a reverse proxy with HTTPS. Optional Basic auth.

## 4. Statistical methods

> **Founding principle.** The draws are independent and (as far as one can test) uniform. No
> method can make one combination more likely than another. The engine therefore separates two
> objectives:
> - **A. Describing the past** (score "statistique"): agreement with historical trends.
> - **B. Increasing the expected gain _if you win_** (score "anti-partage"), by avoiding
>   combinations that other players play a lot. This is the only lever that changes the expected value.

Each statistic is shown **next to its theoretical value under perfect randomness**.

| Method | Implementation | Value | Limits | Role in generation |
|---|---|---|---|---|
| Weighted frequency analysis | counts over 104 draws, z-score vs binomial, Bayesian smoothing | faithful description; would detect a biased machine over a very long period | on 100 draws the gaps are of the same order as the noise (χ² test) | Grid 1 |
| Moving average / weighting of recent draws | exponential moving average, half-life of 12 draws | visualises short-term "trends" | the balls have no memory: a trend does not continue | Grid 2 |
| Temporal analysis | current gap, mean gap, max gap, regularity (CV of gaps), rolling-30 frequency (high and low periods) | describes the history | "a number is due" = gambler's fallacy: the probability stays 6/45 | **control** strategy in the backtest |
| Combinations | pairs/triplets observed vs expected **and vs the maximum expected by chance** (Poisson approximation), parity, small/large, sum, tens, consecutive numbers, repeats | spots anomalies | multiple comparisons: with 990 pairs, some come out often by chance | "paires" component of the combined indicator |
| Probabilistic models | hypergeometric law, χ² uniformity test, exact probabilities per rank | gives the **exact** reference (0.8 correct numbers per grid at Lotto) | confirms that every combination is equal | reference for every comparison |
| Monte-Carlo simulation | 4,000 candidates per grid (Gumbel top-k sampling with no duplicates), 20,000 random grids as the reference for percentiles | explores the space while respecting the constraints | optimises scores, not the probability | generation engine |
| Correlations between numbers | standardised co-occurrence matrix | detects associations | noise dominates | combined indicator |
| **Popularity model** | see § 4.1 | the only dimension that can change the expected value | indirect estimate | analysis only (no longer used by the generator) |

### 4.1 Popularity model (objective B)

**Data used.** For every draw since mid-2022 (458 draws), the API gives the number of Belgian
winners at ranks 3 and 4 (thousands per draw) and the sales. Under uniform play, the expected
number of winners = boards × P(rank). The ratio *observed / expected* varies from **×0.80 to ×1.24**
(5th–95th percentile) depending on the numbers drawn. For example, the draw 5-32-39-41-44-45 had
×0.75, while 3-8-11-20-23-31 had ×1.37. This is direct evidence of number popularity.

**Model.** A weighted ridge regression of `log(observed/expected)` on the numbers drawn, with
causal correction of the level drift (median of the previous 20 draws). The coefficients are
rescaled by k/m because a rank-m winner shares only m of the k numbers.

**Measured quality, out of sample** (fitted on the first 80% of draws, tested on the last 20%):
- **R² = 0.76 for Lotto** (correlation 0.90);
- **R² = 0.81 for EuroMillions** (correlation 0.93).

**Findings.**
- **Lotto**: 7 is the most played number (×1.23), followed by 8, 9, 3, 17, 13. The least played are
  45, 43, 44, 36, 35 (×0.84–0.87).
- **EuroMillions**: 7, 23, 19, 13, 17 are overplayed; 46, 47, 41 are underplayed. The stars show
  almost no preference.
- The **birthday** bias (numbers ≤ 31) is clearly visible in the per-number coefficients.

**A priori part.** Some patterns are never drawn and therefore cannot be estimated: sequences,
arithmetic progressions, alignments on the slip, same units digit, multiples of 5, replay of the
last draw. Their weights are conservative orders of magnitude taken from published studies of
player choices (for example, thousands of players for 1-2-3-4-5-6 in the large lotteries). They are
capped at ×5,000 and **shown as hypotheses** in the UI.

**Expected jackpot share.** The number of other winners is modelled as K ~ Poisson(λ), with
λ = boards × relative popularity / number of combinations. The expected share is then
E[1/(1+K)] = (1 − e^{−λ})/λ. For EuroMillions, Belgian volumes are scaled up to European volumes
using the ratio of all-country winners to Belgian winners on the low ranks.

**Limits.**
- The operator does not publish the grids played. The model infers popularity from the winners,
  which is only an indirect proxy.
- Quick picks (random grids) dilute every preference.
- The patterns are weighted by literature priors, not by Belgian data.
- **The probability of winning is unchanged.** Only the expected amount *if you win* changes.

### 4.2 Generating the 4 grids (rewritten in November 2026)

**Why the first version was wrong.** It *maximised* history-based percentiles (frequency, trend)
and then drew among the top 1% of candidates. Those indicators only change once per draw, so the
same numbers came back again and again. On real data (150 series), number 4 was in **76%** of the
"frequency" grids (13% expected), and numbers 7 and 33 never appeared. The most frequent number came
out 2.7× more often than chance. Worse, what it maximised has no predictive value (see 4.3).

**What the generator does now** (`backend/app/engine/generator.py`, November 2026):

The goal is the **best possible chances** for the money spent. The anti-sharing filter was dropped (it only
changed the expected *share* of a prize, by 1–2%, and slightly biased the numbers).

1. **Uniform randomness.** A random permutation of the numbers (and of the stars), from a numpy generator
   seeded with `secrets.randbits(63)`, is cut into the grids of the series. No number is favoured because of
   its past, and every grid position follows the same law.
2. **Coverage.** The grids of a series never share a number. This maximises P(at least one prize) for a given
   number of grids, and **every disjoint series has exactly the same chances**: there is nothing else to optimise.
3. **Number of grids.** The user picks 1 to 7 grids (Lotto, 42 of 45 numbers) or 1 to 10 (EuroMillions, all 50
   numbers). For EuroMillions only the star **pairs** must be distinct: with disjoint numbers, every set of distinct
   pairs has exactly the same chances (exact enumeration of the 66 star draws), so the 12 stars are not a limit.
   The chances are computed exactly (multivariate hypergeometric law, `exact_disjoint`):

| Grids | Lotto: ≥ 1 prize (disjoint / random) | EuroMillions: ≥ 1 prize (disjoint / random) |
|---|---|---|
| 1 | 9.37% / 9.37% | 7.71% / 7.71% |
| 2 | 18.51% / 17.87% | 15.16% / 14.82% |
| 4 | **36.06%** / 32.55% | **29.29%** / 27.45% |
| 6 | 52.66% / 44.60% | 42.42% / 38.20% |
| 7 | 60.60% / 49.79% | 48.60% / 42.96% |
| 10 | — | 65.65% / 55.16% |

An independent check by the `probabilist` agent found no partially overlapping series that beats a disjoint one
(exact local search around disjoint series, 300 random overlapping configurations per case): for a given number of
grids, disjoint grids give the best chance of at least one prize.

"Analyser mes grilles" (`POST /api/{game}/analyse`) computes the chances of the user's own grids (exact when they
are disjoint, seeded simulation otherwise) and compares them with the best possible series of the same size.

### 4.3 Probabilities: what the player can and cannot change

Calculations by the `probabilist` agent (`.claude/agents/probabilist.md`) on 1,139 real draws per game:

- **Draws are random.** χ² uniformity test: Lotto p = 0.10, EuroMillions p = 0.34.
- **The past does not predict the next draw.** In walk-forward, the correlation between a number's frequency over 104 draws and
  its appearance in the next draw is r = 0.0005 (p = 0.91) for Lotto and r = 0.0012 (p = 0.79) for EuroMillions.
- **Exact probabilities.** Any Lotto prize: 1 in 10.67. Any EuroMillions prize: 1 in 12.97. Jackpot: 1 in 8,145,060 / 139,838,160.
- **Coverage, 4 grids.** The expected number of prizes is fixed (0.375 Lotto, 0.308 EuroMillions). Disjoint grids raise
  P(at least one prize) and lower the variance:

| | 4 random grids | 4 disjoint grids | Variance of number of winning grids |
|---|---|---|---|
| Lotto | 32.55% | **36.06%** | −23% |
| EuroMillions | 27.45% | **29.29%** | −14% |

- **Expected value.** With the mean amounts paid per rank over 2 years (draws with at least one winner in any
  country), the return excluding the jackpot is about 30% of the stake for Lotto and 19% for EuroMillions. Unshared,
  a grid only breaks even with a jackpot of about €8.5M (Lotto) or €282M (EuroMillions, **above the €250M cap**:
  never reached).
- **Sharing.** E[share] = (1 − e^{−λ})/λ. In the Belgian data, Lotto draws made only of numbers ≤ 31 (45 draws) have
  about 1.5× more rank-5 winners than the other draws (Spearman ρ = 0.48 between "numbers ≤ 31" and winners/expected).

Each series shows these figures (`analysis` field of a generation: exact computation for generated series; a seeded
Monte-Carlo simulation of 100,000 draws only for user grids that share numbers). The *Algorithmes* page shows the exact table per rank
(`GET /api/{game}/probabilities`).

## 5. Evaluating the algorithms (backtest)

**Walk-forward protocol with no leakage.**
1. For each test draw *t*, the engine is **rebuilt** from `History.before(t)`, i.e. only the strictly
   earlier draws. An assertion checks that the last date used is before *t*.
2. The popularity model is refitted every 10 draws on that truncated history.
3. A unit test modifies **future** draws and checks that the grids generated for earlier dates do not change.

**Metrics.**
- Mean number of correct numbers vs the theoretical expectation (Lotto 0.8, EuroMillions 0.5) and vs the random strategy.
- 95% confidence interval and p-value. The G grids of one draw are correlated, so inference uses the
  per-draw means (cluster-robust standard error) plus a paired test against random.
- Bonferroni correction for the comparisons.
- Distribution of correct numbers vs the hypergeometric law, ranks reached.
- **Real return** computed with the official amounts per rank of each draw.
- Mean anti-sharing score and expected jackpot share.

**Results (200 Lotto draws up to Nov 2026, 10 grids per draw, balanced setting):**

| Strategy | Correct numbers / grid | p vs theory | Draws with ≥ 1 prize | Expected jackpot share |
|---|---|---|---|---|
| Uniform random | 0.780 | 0.25 | 57.0% | 83.7% |
| **Coverage (current generator)** | 0.810 | 0.57 | **71.5%** | 84.7% |
| Frequencies (control) | 0.797 | 0.91 | 55.5% | 83.9% |
| Trends (control) | 0.841 | 0.09 | 59.0% | 83.6% |
| Overdue numbers (control) | 0.772 | 0.21 | 59.0% | 83.5% |

**Conclusion.** No method beats chance on the number of correct numbers, as theory predicts. With 10 grids per
draw the theoretical gain of coverage on "draws with ≥ 1 prize" is +4 points, smaller than the standard error over
100–200 draws (≈ 4–5 points): this backtest column is noise, and the exact probabilities above are the reference. The history-based methods are kept only as controls.

> A methodological note learned during development: a naive test that treats the grids of one draw as
> independent produced "significant" p-values (0.006). They disappear with the correct inference.
> This is exactly the kind of trap the tool aims to avoid.

## 6. Pages and art direction

| Page | Content |
|---|---|
| **Dashboard** `/` | last official draw (with "verified ×2" badge), sync, analysed draws, χ² test; **the 4 grids** with "Générer 4 nouvelles grilles", per-grid regeneration, favourites, copy, priority setting; most/least frequent numbers, absent numbers, recent draws |
| **Statistiques** `/statistiques` | windows Année / 30 / 60 / 90 / Tout; frequency histogram (or gap / weighted) with expected value; rolling-30 evolution curves; monthly heatmap; sortable table; pairs/triplets vs the chance maximum; parity, small/large, sums, tens, consecutive numbers, repeats; stars |
| **Probabilités** `/algorithmes` | exact table per rank, expected return, break-even jackpot; "Analyser mes grilles" (1–10 grids); configurable backtest (50–300 draws, 5–20 grids) with CI chart, cumulative means, detailed table; method sheets |
| **Historique** `/historique` | favourites and all saved generations |
| **Tirages** `/tirages` | official list, source and per-draw verification status |

**Art direction.** A modern SaaS dashboard (in the spirit of Linear or Vercel):
- Inter typeface, neutral palette with an indigo accent, light and dark themes driven by tokens;
- cards with 16 px radius, tabular figures, discreet and fast animations (< 300 ms, disabled with `prefers-reduced-motion`);
- numbers shown as balls, stars in amber, bonus with a dashed outline;
- desktop sidebar, mobile bottom bar, 44 px touch targets.

There is deliberately no "lottery" iconography: the tool presents itself as data analysis, with the
honesty messages built into the UI.

## 7. Quality

- 44 tests (`backend/tests`):
  - official rules and exact probabilities;
  - parser (valid draws, rejected cases, the API's padded `drawType`);
  - no duplicates on sync;
  - sync behaviour when the source is down;
  - throttling;
  - rule compliance of 90 generated series (count, range, no duplicates, extras, 4 disjoint grids);
  - **uniformity** of the generator (χ² over 400 series, no number missing) and bounded bias under the default filter;
  - batch analysis checked against the exact probabilities (single grid, 4 disjoint grids);
  - single-slot regeneration;
  - popularity model (planted preferences recovered);
  - **no look-ahead** in the backtest;
  - API: validation, security headers, Basic auth (including a regression test for the Host header bypass), POST rate limiting, history pruning.
- Security:
  - parameterised SQL;
  - bounded parameters;
  - outbound URLs built from constants;
  - responses and xlsx files size-limited (zip-bomb guard);
  - CSP and security headers;
  - generic errors returned to the client;
  - non-root, read-only container.
- Review agents (`.claude/agents/`): `security-auditor`, `ui-challenger` and `probabilist` (re-derives every probability, simulates the generator, hunts statistical traps).
