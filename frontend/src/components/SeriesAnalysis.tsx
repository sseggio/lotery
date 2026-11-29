import { BatchAnalysis } from "../lib/api";
import { fmtInt, fmtNum, fmtPct } from "../lib/format";
import { Card } from "./ui";

const pct = (x: number, d = 1) => fmtPct(x * 100, d);

/** What a series of grids is worth, in plain probabilities (computed by the backend). */
export function SeriesAnalysis({ a, odds }: { a: BatchAnalysis; odds: number }) {
  const gain = (a.p_at_least_one_prize - a.p_at_least_one_prize_independent) * 100;
  const rows: { label: string; value: string; sub: string }[] = [
    {
      label: "Au moins un gain",
      value: pct(a.p_at_least_one_prize),
      sub: `contre ${pct(a.p_at_least_one_prize_independent)} pour ${a.n_grids} grilles au hasard (${gain >= 0 ? "+" : ""}${fmtNum(gain, 1)} pt)`,
    },
    {
      label: `Au moins une grille à ${a.big_prize_label.replace(" ou plus", "+")}`,
      value: pct(a.p_at_least_one_big, 2),
      sub: `contre ${pct(a.p_at_least_one_big_independent, 2)} au hasard`,
    },
    {
      label: "Jackpot",
      value: `1 sur ${fmtInt(Math.round(odds / a.n_grids))}`,
      sub: `${a.n_grids} grilles × 1 chance sur ${fmtInt(odds)}, quelle que soit la méthode`,
    },
  ];
  if (a.return_excl_jackpot_pct != null && a.ev_excl_jackpot_eur != null) {
    rows.push({
      label: "Retour moyen hors jackpot",
      value: `${fmtNum(a.ev_excl_jackpot_eur, 2)} € pour ${fmtNum(a.cost_eur, 2)} €`,
      sub: `${fmtPct(a.return_excl_jackpot_pct, 0)} de la mise, d'après les gains moyens réellement payés`,
    });
  }
  return (
    <Card className="p-4 sm:p-5">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between">
        <h3 className="text-sm font-semibold">Ce que vaut cette série</h3>
        <span className="text-xs text-muted">
          {a.distinct_numbers} numéros différents · {a.max_shared_numbers === 0 ? "aucun numéro en commun" : `jusqu'à ${a.max_shared_numbers} en commun`}
        </span>
      </div>
      <dl className="mt-3 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {rows.map((r) => (
          <div key={r.label} className="min-w-0">
            <dt className="text-xs text-muted">{r.label}</dt>
            <dd className="mt-0.5 text-lg font-semibold tabular">{r.value}</dd>
            <dd className="text-xs leading-snug text-muted">{r.sub}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 border-t border-border pt-3 text-xs leading-relaxed text-muted">
        Le nombre moyen de gains est le même pour toutes les méthodes ({fmtNum(a.expected_prizes, 2)} par série) : on ne peut pas
        « prévoir » un tirage. Des grilles sans numéro commun ne perdent pas toutes en même temps, ce qui augmente la
        probabilité d'au moins un gain et réduit l'écart-type ({fmtNum(a.std_prizes, 2)} contre {fmtNum(a.std_prizes_independent, 2)}).
        {a.break_even_jackpot_eur != null && (a.break_even_reachable === false
          ? <> Même un jackpot au plafond ne rend pas une grille rentable en moyenne (il faudrait ≈ {fmtNum(a.break_even_jackpot_eur / 1e6, 0)} M€ non partagés).</>
          : <> Une grille ne devient rentable en moyenne qu'à partir d'un jackpot d'environ {fmtNum(a.break_even_jackpot_eur / 1e6, 1)} M€ non partagé.</>)}
        {" "}Simulation de {fmtInt(a.n_simulations)} tirages officiels.
      </p>
    </Card>
  );
}
