import { CheckCircle2, FlaskConical, Scale } from "lucide-react";
import { useEffect, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, ErrorBar, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { axisProps, useChartColors } from "../components/charts";
import { SeriesAnalysis } from "../components/SeriesAnalysis";
import { Card, cx, ErrorState, SectionTitle, Segmented, Skeleton } from "../components/ui";
import { api, Backtest, GameInfo, Probabilities } from "../lib/api";
import { useApp } from "../lib/app-context";
import { fmtDate, fmtInt, fmtNum, fmtP, fmtPct, fmtShort } from "../lib/format";
import { useAsync } from "../lib/hooks";

const METHODS = [
  { name: "Tirage uniforme (graine cryptographique)", what: "Chaque grille est tirée au hasard parmi toutes les combinaisons autorisées, avec une graine issue du générateur cryptographique du système.",
    pro: "Aucun numéro n'est favorisé pour son passé : sur des milliers de séries, chaque numéro sort aussi souvent que le hasard le prévoit (test χ² dans les tests automatiques). Les grilles sont tirées ensemble : la dernière suit la même loi que la première.",
    con: "Ne « bat » pas le hasard : c'est impossible, chaque combinaison a la même probabilité.", use: "Base de toutes les grilles générées." },
  { name: "Couverture (grilles disjointes)", what: "Les grilles d'une série n'ont aucun numéro commun (à l'EuroMillions, des paires d'étoiles toutes différentes suffisent).",
    pro: "À coût égal, augmente la probabilité d'au moins un gain (Lotto : 36,1 % contre 32,6 % pour 4 grilles au hasard ; EuroMillions : 29,3 % contre 27,4 %) et réduit la variance.",
    con: "Le nombre moyen de gains est inchangé (0,375 pour 4 grilles au Lotto) : on répartit le risque, on ne crée pas de chance. Toutes les séries disjointes ont exactement les mêmes chances : il n'y a rien d'autre à optimiser.", use: "Toutes les séries générées." },
  { name: "Plus de grilles, chances cumulées", what: "Chaque grille disjointe ajoute environ 8 points de probabilité d'au moins un gain au Lotto (de 9,4 % pour 1 grille à 60,6 % pour 7).",
    pro: "C'est le seul moyen d'augmenter ses chances : jouer plus de grilles, et des grilles qui ne se recouvrent pas.",
    con: "Le coût augmente proportionnellement, et le retour moyen par euro misé ne change pas (≈ 30 % hors jackpot au Lotto).",
    use: "Choix du nombre de grilles (1 à 7 au Lotto, 1 à 10 à l'EuroMillions : 65,6 % d'au moins un gain avec 10 grilles)." },
  { name: "Analyse fréquentielle, tendances, retards", what: "Fréquence sur ~1 an, moyenne mobile exponentielle, tirages depuis la dernière sortie.",
    pro: "Décrit fidèlement le passé (pages Statistiques).",
    con: "Sur 2016–2026, la fréquence passée d'un numéro n'a aucune corrélation avec sa sortie au tirage suivant (corrélation ≈ 0 au Lotto comme à l'EuroMillions). Croire qu'un numéro « doit » sortir est l'erreur du joueur.",
    use: "Témoins dans le backtest uniquement. L'ancienne version les maximisait, d'où les mêmes numéros dans toutes les grilles." },
  { name: "Loi hypergéométrique et calcul exact", what: "Probabilité exacte de chaque rang, espérance du nombre de bons numéros, retour moyen d'après les gains moyens réellement payés.",
    pro: "Donne la référence : 0,8 bon numéro par grille au Lotto, 1 gain sur 10,7 grilles, retour moyen hors jackpot ≈ 30 % de la mise au Lotto, ≈ 19 % à l'EuroMillions.",
    con: "Confirme qu'aucune combinaison n'est plus probable qu'une autre et que l'espérance reste inférieure à la mise.", use: "Tableau des probabilités et analyse de chaque série." },
];

// Short labels for the backtest chart.
const SHORT: Record<string, string> = {
  aleatoire: "Hasard", couverture: "Couverture", frequence: "Fréquences", tendance: "Tendances", retard: "Retards",
};

function ProbabilitySection({ game, info }: { game: string; info?: GameInfo }) {
  const pr = useAsync<Probabilities>(() => api.probabilities(game as "lotto"), [game]);
  const d = pr.data;
  return (
    <section aria-labelledby="proba-title">
      <SectionTitle id="proba-title" title="Probabilités exactes"
        subtitle="Pour une grille, quelle qu'elle soit. Montants : moyenne des gains réellement payés par rang." />
      {pr.error && <ErrorState message={pr.error} onRetry={pr.reload} />}
      {!d ? <Skeleton className="h-64" /> : (
        <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
          <Card className="min-w-0 p-4 sm:p-5">
            <div className="overflow-x-auto">
              <table className="w-full text-sm tabular">
                <caption className="sr-only">Probabilité et gain moyen par rang</caption>
                <thead className="text-left text-xs text-muted">
                  <tr><th className="py-2 pr-3 font-medium">Rang</th><th className="pr-3 text-right font-medium">1 chance sur</th>
                    <th className="hidden pr-3 text-right font-medium sm:table-cell">Probabilité</th><th className="text-right font-medium">Gain moyen</th></tr>
                </thead>
                <tbody>
                  {d.tiers.map((t, i) => (
                    <tr key={t.tier} className="border-t border-border">
                      <td className="py-1.5 pr-3 font-medium">{t.tier}</td>
                      <td className="pr-3 text-right">{fmtInt(Math.round(t.one_in))}</td>
                      <td className="hidden pr-3 text-right text-muted sm:table-cell">{t.probability < 1e-4 ? t.probability.toExponential(2).replace(".", ",") : fmtPct(t.probability * 100, 2)}</td>
                      <td className="text-right">{t.mean_amount_eur == null ? "—" : i === 0 ? "variable" : `${fmtNum(t.mean_amount_eur, t.mean_amount_eur < 100 ? 2 : 0)} €`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card className="flex flex-col gap-3 p-4 text-sm sm:p-5">
            <div><div className="label">Gagner un lot (n'importe quel rang)</div>
              <div className="text-2xl font-semibold tabular">1 sur {fmtNum(1 / d.p_any_prize, 1)}</div></div>
            <div><div className="label">Retour moyen hors jackpot</div>
              <div className="text-2xl font-semibold tabular">{fmtNum(d.expected_value.ev_excl_jackpot_eur, 2)} € <span className="text-sm font-normal text-muted">pour {fmtNum(d.expected_value.price_eur, 2)} € misés ({fmtPct(d.expected_value.return_excl_jackpot_pct, 0)})</span></div></div>
            <div><div className="label">Jackpot à partir duquel une grille est rentable en moyenne</div>
              <div className="text-2xl font-semibold tabular">≈ {fmtNum(d.expected_value.break_even_jackpot_eur / 1e6, 1)} M€</div>
              <div className="text-xs text-muted">{d.expected_value.break_even_reachable
                ? "s'il n'est pas partagé ; avec le partage, il faut davantage."
                : `au-delà du plafond officiel de ${fmtNum((d.expected_value.jackpot_cap_eur ?? 0) / 1e6, 0)} M€ : jamais atteint, l'espérance reste inférieure à la mise.`}</div></div>
            <p className="mt-auto text-xs leading-relaxed text-muted">
              {info ? `Jackpot : 1 chance sur ${fmtInt(info.n_combinations)}. ` : ""}Les tirages sont indépendants : ces probabilités sont les mêmes
              à chaque tirage, pour toutes les grilles, quel que soit l'historique. Gains moyens sur les {d.prize_window_draws} derniers tirages.
            </p>
          </Card>
        </div>
      )}
    </section>
  );
}

function BacktestSection({ game, info }: { game: string; info?: GameInfo }) {
  const c = useChartColors();
  const [n, setN] = useState("100");
  const [per, setPer] = useState("10");
  const bt = useAsync<Backtest>(() => api.backtest(game as "lotto", Number(n), Number(per)), [game, n, per]);
  const d = bt.data;
  const others = d?.results.filter((r) => r.strategy !== "aleatoire") ?? [];
  const anySig = others.some((r) => r.significant_bonferroni);
  const random = d?.results.find((r) => r.strategy === "aleatoire");

  const chartData = d?.results.map((r) => ({ name: SHORT[r.strategy] ?? r.label, key: r.strategy, mean: r.mean_hits, err: [r.mean_hits - r.ci95[0], r.ci95[1] - r.mean_hits] }));
  const cum = d ? d.test_dates.map((date, i) => {
    const row: Record<string, number | string> = { date };
    d.results.forEach((r) => { row[r.strategy] = r.cumulative_mean[i]; });
    return row;
  }) : [];

  return (
    <section aria-labelledby="bt-title" className="space-y-4">
      <SectionTitle id="bt-title" title="Backtesting des stratégies"
        subtitle="Chaque stratégie est rejouée dans le passé : pour chaque tirage, seuls les tirages antérieurs sont utilisés."
        action={
          <div className="flex flex-wrap gap-2">
            <Segmented size="sm" label="Nombre de tirages testés" value={n} onChange={setN}
              options={[{ value: "50", label: "50 tirages" }, { value: "100", label: "100" }, { value: "200", label: "200" }, { value: "300", label: "300" }]} />
            <Segmented size="sm" label="Grilles par tirage" value={per} onChange={setPer}
              options={[{ value: "5", label: "5 grilles" }, { value: "10", label: "10" }, { value: "20", label: "20" }]} />
          </div>
        } />
      {bt.error && <ErrorState message={bt.error} onRetry={bt.reload} />}
      {bt.loading && (
        <Card className="p-6">
          <div className="flex items-center gap-3 text-sm text-muted"><FlaskConical className="h-4 w-4 animate-pulse" aria-hidden />Simulation en cours (jusqu'à une minute la première fois, ensuite en cache)…</div>
          <Skeleton className="mt-4 h-64" />
        </Card>
      )}
      {d && !bt.loading && (
        <>
          <Card className={cx("flex flex-col gap-3 p-5 sm:flex-row sm:items-center", anySig ? "border-warn/40" : "border-good/30")}>
            <span className={cx("inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl", anySig ? "bg-warn/10 text-warn" : "bg-good/10 text-good")} aria-hidden>
              {anySig ? <Scale className="h-5 w-5" /> : <CheckCircle2 className="h-5 w-5" />}
            </span>
            <div className="text-sm leading-relaxed">
              <div className="font-semibold">
                {anySig ? "Un écart statistiquement significatif apparaît — probablement fortuit, à revérifier sur d'autres périodes."
                  : "Aucune stratégie ne fait significativement mieux (ni moins bien) que le hasard."}
              </div>
              <div className="text-muted">
                {fmtInt(d.n_test_draws)} tirages testés du {fmtDate(d.first_test_date)} au {fmtDate(d.last_test_date)}, {fmtInt(d.n_grids_per_strategy)} grilles par stratégie.
                Attendu théorique : {fmtNum(d.theoretical_mean_hits, 2)} bon numéro par grille. Hasard observé : {random ? fmtNum(random.mean_hits, 3) : "—"}.
              </div>
            </div>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-4 sm:p-5">
              <h3 className="text-sm font-semibold">Bons numéros par grille (moyenne, IC 95 %)</h3>
              <p className="text-xs text-muted">Ligne pointillée : espérance théorique exacte</p>
              <div className="h-64" role="img" aria-label="Moyenne de bons numéros par stratégie avec intervalles de confiance">
                <ResponsiveContainer>
                  <BarChart data={chartData} layout="vertical" margin={{ top: 4, right: 16, left: 4, bottom: 0 }}>
                    <CartesianGrid horizontal={false} stroke={c.grid} />
                    <YAxis type="category" dataKey="name" {...axisProps(c)} width={92} />
                    <XAxis type="number" {...axisProps(c)} domain={[0, "auto"]} tickFormatter={(v) => fmtNum(v, 2)} />
                    <Tooltip formatter={(v: number) => fmtNum(v, 3)} />
                    <ReferenceLine x={d.theoretical_mean_hits} stroke={c.fg} strokeDasharray="5 4" />
                    <Bar dataKey="mean" name="Moyenne" radius={[0, 6, 6, 0]} isAnimationActive={false}>
                      {chartData?.map((x, i) => <Cell key={x.key} fill={x.key === "aleatoire" ? c.muted : c.series[i % c.series.length]} />)}
                      <ErrorBar dataKey="err" width={6} stroke={c.fg} strokeWidth={1.2} direction="x" />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card className="p-4 sm:p-5">
              <h3 className="text-sm font-semibold">Moyenne cumulée au fil des tirages</h3>
              <p className="text-xs text-muted">Toutes les courbes convergent vers {fmtNum(d.theoretical_mean_hits, 2)}</p>
              <div className="h-64" role="img" aria-label="Évolution de la moyenne cumulée par stratégie">
                <ResponsiveContainer>
                  <LineChart data={cum} margin={{ top: 12, right: 8, left: -14, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke={c.grid} />
                    <XAxis dataKey="date" {...axisProps(c)} tickFormatter={fmtShort} minTickGap={40} />
                    <YAxis {...axisProps(c)} domain={["auto", "auto"]} tickFormatter={(v) => fmtNum(v, 2)} />
                    <Tooltip labelFormatter={(l) => fmtDate(String(l))} formatter={(v: number) => fmtNum(v, 3)} />
                    <ReferenceLine y={d.theoretical_mean_hits} stroke={c.fg} strokeDasharray="5 4" />
                    {d.results.map((r, i) => (
                      <Line key={r.strategy} dataKey={r.strategy} name={SHORT[r.strategy] ?? r.label} dot={false} isAnimationActive={false}
                        stroke={r.strategy === "aleatoire" ? c.muted : c.series[i % c.series.length]} strokeWidth={r.strategy === "aleatoire" ? 2.5 : 1.6} />
                    ))}
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          <Card className="p-4 sm:p-5">
            <h3 className="text-sm font-semibold">Comparaison détaillée</h3>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[780px] text-sm tabular">
                <caption className="sr-only">Résultats du backtest par stratégie</caption>
                <thead className="text-left text-xs text-muted">
                  <tr>
                    <th className="sticky left-0 z-[1] bg-surface py-2 pr-3 font-medium">Stratégie</th><th className="pr-3 font-medium">Bons n°/grille</th>
                    <th className="pr-3 font-medium" title="Écart à l'espérance théorique">vs théorie</th><th className="pr-3 font-medium">IC 95 %</th>
                    <th className="pr-3 font-medium" title="p-value (inférence par tirage, robuste à la corrélation des grilles)">p</th>
                    <th className="pr-3 font-medium" title="Test apparié contre la stratégie aléatoire">p vs hasard</th>
                    <th className="pr-3 font-medium">≥ 3 bons</th>
                    <th className="pr-3 font-medium" title="Part des tirages où au moins une des grilles a gagné un lot">Tirages gagnants</th>
                    <th className="pr-3 font-medium" title="Gains réels (montants officiels par rang) / mises">Retour réel</th>
                  </tr>
                </thead>
                <tbody>
                  {d.results.map((r) => (
                    <tr key={r.strategy} className={cx("border-t border-border", r.strategy === "aleatoire" && "bg-surface-2/60")}>
                      <td className={cx("sticky left-0 z-[1] py-2 pr-3 font-medium", r.strategy === "aleatoire" ? "bg-surface-2" : "bg-surface")}>{r.label}</td>
                      <td className="pr-3">{fmtNum(r.mean_hits, 3)}</td>
                      <td className={cx("pr-3", !r.significant_bonferroni ? "text-muted" : r.delta_vs_theory_pct > 0 ? "text-good" : "text-bad")}
                        title={r.significant_bonferroni ? "Écart significatif" : "Écart non significatif (bruit statistique)"}>{r.delta_vs_theory_pct > 0 ? "+" : ""}{fmtNum(r.delta_vs_theory_pct, 1)} %</td>
                      <td className="pr-3 text-muted">[{fmtNum(r.ci95[0], 3)} ; {fmtNum(r.ci95[1], 3)}]</td>
                      <td className={cx("pr-3", r.significant && "font-semibold text-warn")}>{fmtP(r.p_value)}</td>
                      <td className="pr-3">{r.p_value_vs_random != null ? fmtP(r.p_value_vs_random) : "—"}</td>
                      <td className="pr-3">{fmtNum(r.at_least_3_pct, 2)} %</td>
                      <td className="pr-3">{r.draws_with_prize_pct != null ? fmtPct(r.draws_with_prize_pct, 1) : "—"}</td>
                      <td className="pr-3">{fmtPct(r.return_pct, 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-3 text-xs leading-relaxed text-muted">
              {d.method} Les grilles d'un même tirage étant corrélées, les p-values sont calculées sur les moyennes par tirage.
              Correction de Bonferroni pour {others.length} comparaisons : seuil {fmtNum(0.05 / Math.max(1, others.length), 3)}.
              « Tirages gagnants » et « retour réel » sont très bruités sur quelques centaines de tirages (un seul gros lot change tout) :
              pour la couverture, référez-vous aux probabilités exactes de chaque série. Le « retour réel » utilise les montants officiels publiés pour chaque rang ; il est dominé par la rareté des gros lots
              {info ? ` (probabilité du rang 1 : 1 sur ${fmtInt(info.n_combinations)})` : ""}.
            </p>
          </Card>
        </>
      )}
    </section>
  );
}

type Draft = { numbers: number[]; extras: number[] };

function AnalyseMyGrids({ game, info }: { game: string; info?: GameInfo }) {
  const [grids, setGrids] = useState<Draft[]>([{ numbers: [], extras: [] }]);
  const [active, setActive] = useState(0);
  const [res, setRes] = useState<Awaited<ReturnType<typeof api.analyse>>>();
  const [err, setErr] = useState<string>();
  const [busy, setBusy] = useState(false);
  useEffect(() => { setGrids([{ numbers: [], extras: [] }]); setActive(0); setRes(undefined); }, [game]);
  if (!info) return null;
  const k = info.main.picks;
  const ke = info.extra?.picks ?? 0;
  const cur = grids[active] ?? grids[0];
  const complete = (g: Draft) => g.numbers.length === k && g.extras.length === ke;
  const ready = grids.every(complete);
  const update = (patch: Partial<Draft>) => { setRes(undefined); setGrids(grids.map((g, i) => (i === active ? { ...g, ...patch } : g))); };
  const toggle = (arr: number[], n: number, max: number) =>
    arr.includes(n) ? arr.filter((x) => x !== n) : arr.length < max ? [...arr, n].sort((a, b) => a - b) : arr;
  const usedElsewhere = new Set(grids.flatMap((g, i) => (i === active ? [] : g.numbers)));

  async function run() {
    setErr(undefined);
    setBusy(true);
    try { setRes(await api.analyse(game as "lotto", grids.map((g) => ({ numbers: g.numbers, extras: ke ? g.extras : null })))); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <section aria-labelledby="mine-title">
      <SectionTitle id="mine-title" title="Analyser mes grilles"
        subtitle="Saisissez les grilles que vous jouez d'habitude : on calcule vos chances et on les compare au meilleur possible." />
      <Card className="p-4 sm:p-6">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Vos grilles">
          {grids.map((g, i) => (
            <button key={i} role="tab" aria-selected={i === active} onClick={() => setActive(i)}
              className={cx("inline-flex min-h-[44px] items-center gap-2 rounded-full px-4 text-sm font-medium ring-1 ring-inset transition-colors",
                i === active ? "bg-fg text-bg ring-fg" : "bg-surface-2 text-muted ring-border hover:text-fg")}>
              Grille {i + 1}{complete(g) ? <CheckCircle2 className="h-3.5 w-3.5" aria-label="complète" /> : <span className="text-xs tabular">{g.numbers.length}/{k}</span>}
            </button>
          ))}
          {grids.length < 10 && (
            <button className="btn-ghost px-4" onClick={() => { setGrids([...grids, { numbers: [], extras: [] }]); setActive(grids.length); setRes(undefined); }}>
              + Ajouter une grille
            </button>
          )}
          {grids.length > 1 && (
            <button className="min-h-[44px] px-2 text-sm text-muted underline-offset-2 hover:text-bad hover:underline"
              onClick={() => { setGrids(grids.filter((_, i) => i !== active)); setActive(Math.max(0, active - 1)); setRes(undefined); }}>
              Supprimer la grille {active + 1}
            </button>
          )}
        </div>

        <div className="mt-4 grid grid-cols-7 gap-1.5 sm:grid-cols-[repeat(15,minmax(0,1fr))]" role="group" aria-label={`Numéros de la grille ${active + 1}`}>
          {Array.from({ length: info.main.high }, (_, i) => i + 1).map((n) => {
            const on = cur.numbers.includes(n);
            return (
              <button key={n} onClick={() => update({ numbers: toggle(cur.numbers, n, k) })} aria-pressed={on}
                title={usedElsewhere.has(n) ? "Déjà dans une autre de vos grilles" : undefined}
                className={cx("relative aspect-square min-h-[44px] rounded-xl text-xs font-semibold tabular ring-1 ring-inset transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  on ? "bg-accent text-accent-fg ring-accent" : usedElsewhere.has(n) ? "bg-surface-2 text-muted ring-2 ring-warn/70" : "bg-surface-2 text-muted ring-border hover:text-fg")}>
                {n}
                {usedElsewhere.has(n) && <><span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-warn" aria-hidden /><span className="sr-only"> (déjà dans une autre grille)</span></>}
              </button>
            );
          })}
        </div>
        {info.extra && (
          <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label={`Étoiles de la grille ${active + 1}`}>
            {Array.from({ length: info.extra.high }, (_, i) => i + 1).map((n) => (
              <button key={n} onClick={() => update({ extras: toggle(cur.extras, n, ke) })} aria-pressed={cur.extras.includes(n)}
                className={cx("h-10 w-10 rounded-full text-xs font-semibold ring-1 ring-inset focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  cur.extras.includes(n) ? "ball-star text-[#3a2400] ring-star" : "bg-surface-2 text-muted ring-border")}>{n}</button>
            ))}
          </div>
        )}
        <p className="mt-2 text-xs text-muted"><span className="mr-1 inline-block h-3 w-3 rounded ring-2 ring-warn/70 align-middle" aria-hidden />contour orange : numéro déjà présent dans une autre de vos grilles</p>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button className="btn-primary" disabled={!ready || busy} onClick={run}>{busy ? "Calcul…" : `Analyser ${grids.length > 1 ? `mes ${grids.length} grilles` : "ma grille"}`}</button>
          <button className="btn-ghost" onClick={() => { setGrids([{ numbers: [], extras: [] }]); setActive(0); setRes(undefined); }}>Tout effacer</button>
        </div>
        {err && <div className="mt-3"><ErrorState message={err} /></div>}
      </Card>
      {res && <div className="mt-4 animate-fade"><SeriesAnalysis a={res.analysis} odds={info.n_combinations} title="Vos chances" /></div>}
    </section>
  );
}

export default function Algorithms() {
  const { game, info } = useApp();
  return (
    <div className="space-y-10">
      <div>
        <p className="label">Probabilités</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight sm:text-4xl">Ce qui change vos chances, <span className="text-gradient">et ce qui ne les change pas</span></h1>
        <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted">
          Calculs exacts, analyse de vos propres grilles, et preuve sur des tirages réels que les méthodes « numéros chauds » ne battent pas le hasard.
        </p>
      </div>
      <ProbabilitySection game={game} info={info} />
      <AnalyseMyGrids game={game} info={info} />
      <BacktestSection game={game} info={info} />
      <section aria-labelledby="methods-title">
        <SectionTitle id="methods-title" title="Méthodes étudiées" subtitle="Intérêt, limites et rôle de chaque approche." />
        <div className="grid gap-4 md:grid-cols-2">
          {METHODS.map((m) => (
            <Card key={m.name} className="p-4 sm:p-5">
              <h3 className="font-semibold tracking-tight">{m.name}</h3>
              <p className="mt-1 text-sm text-muted">{m.what}</p>
              <dl className="mt-3 space-y-2 text-sm">
                <div><dt className="label text-good">Intérêt</dt><dd>{m.pro}</dd></div>
                <div><dt className="label text-bad">Limites</dt><dd>{m.con}</dd></div>
                <div><dt className="label text-accent">Contribution</dt><dd>{m.use}</dd></div>
              </dl>
            </Card>
          ))}
        </div>
      </section>
    </div>
  );
}
