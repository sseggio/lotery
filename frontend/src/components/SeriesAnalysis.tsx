import { BatchAnalysis } from "../lib/api";
import { fmtInt, fmtNum, fmtPct } from "../lib/format";
import { Card } from "./ui";

const pct = (x: number, d = 1) => fmtPct(x * 100, d);

/** What a series of grids is worth, in plain probabilities (computed by the backend). */
export function SeriesAnalysis({ a, odds, title = "Détail de cette série" }: { a: BatchAnalysis; odds: number; title?: string }) {
  const rows: { label: string; value: string; sub: string }[] = [
    {
      label: "Au moins un gain",
      value: pct(a.p_at_least_one_prize),
      sub: a.p_at_least_one_prize_optimal != null && a.p_at_least_one_prize + 1e-6 < a.p_at_least_one_prize_optimal
        ? `le maximum possible avec ${a.n_grids} grilles est ${pct(a.p_at_least_one_prize_optimal)}`
        : `le maximum possible avec ${a.n_grids} grille${a.n_grids > 1 ? "s" : ""}`,
    },
    {
      label: "Au moins une grille à 3 bons numéros ou plus",
      value: pct(a.p_at_least_one_big, 2),
      sub: `1 chance sur ${fmtNum(1 / a.p_at_least_one_big, 0)}`,
    },
    {
      label: "Jackpot",
      value: `1 sur ${fmtInt(Math.round(odds / a.n_grids))}`,
      sub: "comme toute série du même nombre de grilles",
    },
  ];
  if (a.return_excl_jackpot_pct != null && a.ev_excl_jackpot_eur != null) {
    rows.push({
      label: "Gain moyen hors jackpot",
      value: `${fmtNum(a.ev_excl_jackpot_eur, 2)} €`,
      sub: `pour ${fmtNum(a.cost_eur, 2)} € misés (${fmtPct(a.return_excl_jackpot_pct, 0)})`,
    });
  }
  return (
    <Card className="p-4 sm:p-6">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between">
        <h3 className="text-base font-semibold tracking-tight">{title}</h3>
        <span className="text-xs text-muted">
          {a.distinct_numbers} numéros différents · {a.max_shared_numbers === 0 ? "aucun numéro en commun" : `jusqu'à ${a.max_shared_numbers} numéros en commun`}
          {" "}· {a.method === "exact" ? "calcul exact" : `simulation de ${fmtInt(a.n_simulations)} tirages`}
        </span>
      </div>
      <dl className="mt-4 grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
        {rows.map((r) => (
          <div key={r.label} className="min-w-0 rounded-2xl bg-surface-2/60 p-3.5">
            <dt className="text-xs text-muted">{r.label}</dt>
            <dd className="mt-1 text-xl font-semibold tracking-tight tabular">{r.value}</dd>
            <dd className="mt-0.5 text-xs leading-snug text-muted">{r.sub}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-xs leading-relaxed text-muted">
        Le nombre moyen de gains ne dépend pas des numéros choisis ({fmtNum(a.expected_prizes, 2)} par série) : un tirage ne se prévoit pas.
        Des grilles sans numéro commun ne perdent pas toutes en même temps, ce qui maximise la probabilité d'au moins un gain.
        {a.break_even_jackpot_eur != null && (a.break_even_reachable === false
          ? <> Même au plafond, le jackpot ne rend pas une grille rentable en moyenne.</>
          : <> Une grille n'est rentable en moyenne qu'avec un jackpot d'environ {fmtNum(a.break_even_jackpot_eur / 1e6, 1)} M€ non partagé.</>)}
      </p>
    </Card>
  );
}
