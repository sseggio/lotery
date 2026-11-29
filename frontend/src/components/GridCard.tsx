import { Check, ChevronDown, Copy, RefreshCw, Star } from "lucide-react";
import { useState } from "react";
import { Grid } from "../lib/api";
import { fmtNum, fmtPct } from "../lib/format";
import { Balls, Card, cx, ScoreBar } from "./ui";

const plural = (n: number, w: string) => `${n} ${w}${n > 1 ? "s" : ""}`;

const SLOT_TONES = ["from-indigo-500/15", "from-emerald-500/15", "from-amber-500/15", "from-rose-500/15"];

export function GridCard({ grid, onRegenerate, onFavorite, busy, compact = false }: {
  grid: Grid; onRegenerate?: () => void; onFavorite?: (fav: boolean) => void; busy?: boolean; compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const d = grid.details;
  const pop = d.popularity;
  const legacy = grid.strategy !== "couverture";

  async function copy() {
    const txt = grid.numbers.join(" - ") + (grid.extras ? `  ★ ${grid.extras.join(" - ")}` : "");
    try { await navigator.clipboard.writeText(txt); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* no clipboard */ }
  }

  return (
    <Card className={cx("relative flex flex-col overflow-hidden transition-opacity", busy && "opacity-60")}>
      <div className={cx("pointer-events-none absolute inset-x-0 top-0 h-24 bg-gradient-to-b to-transparent", SLOT_TONES[(grid.slot - 1) % 4])} aria-hidden />
      <div className="relative flex items-start justify-between gap-2 p-4 pb-2 sm:p-5 sm:pb-2">
        <div className="min-w-0">
          <div className="label">Grille {grid.slot}</div>
          <h3 className="mt-0.5 truncate text-base font-semibold tracking-tight">{d.strategy_label}</h3>
        </div>
        <div className="-mr-2 -mt-1 flex shrink-0">
          <button className="icon-btn" onClick={copy} aria-label="Copier les numéros" title="Copier">
            {copied ? <Check className="h-4 w-4 text-good" aria-hidden /> : <Copy className="h-4 w-4" aria-hidden />}
          </button>
          {onFavorite && (
            <button className="icon-btn" onClick={() => onFavorite(!grid.favorite)} aria-pressed={grid.favorite}
              aria-label={grid.favorite ? "Retirer des favoris" : "Ajouter aux favoris"} title="Favori">
              <Star className={cx("h-4 w-4", grid.favorite && "fill-star text-star")} aria-hidden />
            </button>
          )}
          {onRegenerate && (
            <button className="icon-btn" onClick={onRegenerate} disabled={busy} aria-label={`Régénérer la grille ${grid.slot}`} title="Régénérer cette grille">
              <RefreshCw className={cx("h-4 w-4", busy && "animate-spin")} aria-hidden />
            </button>
          )}
        </div>
      </div>

      <div className="relative px-4 sm:px-5">
        <Balls key={grid.id} numbers={grid.numbers} extras={grid.extras} size={compact ? "md" : "lg"} label={`Grille ${grid.slot}`} />
      </div>

      <div className={cx("relative mt-4 grid grid-cols-1 gap-2.5 px-4 sm:gap-4 sm:px-5", legacy && "sm:grid-cols-2")}>
        <ScoreBar label="Anti-partage (estimation)" value={grid.anti_score} tone="good" hint="Part des grilles aléatoires jugées plus jouées que celle-ci. Ne change pas la probabilité de gain, seulement la part espérée en cas de gain." />
        {legacy && <ScoreBar label="Statistique (ancienne méthode)" value={grid.stat_score} hint="Accord avec les fréquences passées. Sans valeur prédictive : retiré des nouvelles grilles." />}
      </div>

      <div className="relative mt-4 flex flex-wrap gap-1.5 px-4 sm:px-5">
        <span className="chip">
          Jouée ≈ ×{fmtNum(pop.relative_popularity)} vs grille moyenne
        </span>
        <span className={cx("chip", Math.round(pop.gain_vs_average_pct) > 0 && "border-good/30 text-good")}
          title="Part du jackpot espérée en cas de gain, par rapport à une grille moyenne (estimation)">
          {Math.round(pop.gain_vs_average_pct) === 0 ? "Part de jackpot ≈ moyenne"
            : <>≈ {pop.gain_vs_average_pct > 0 ? "+" : "−"}{fmtPct(Math.abs(pop.gain_vs_average_pct), 0)} de jackpot si gain</>}
        </span>
        <span className="chip">Somme {d.structure.sum}</span>
        <span className="chip">{plural(d.structure.odd, "impair")} · {plural(d.structure.even, "pair")}</span>
      </div>

      <div className="relative mt-auto px-2 pb-2 pt-3">
        <button onClick={() => setOpen(!open)} aria-expanded={open}
          className="flex min-h-[44px] w-full items-center justify-between rounded-xl px-3 text-sm font-medium text-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
          Pourquoi cette grille ?
          <ChevronDown className={cx("h-4 w-4 transition-transform", open && "rotate-180")} aria-hidden />
        </button>
        {open && (
          <div className="animate-fade space-y-3 px-3 pb-3 text-sm">
            <p className="text-muted">{d.strategy_description}</p>
            <ul className="space-y-1.5">
              {d.reasons.map((r) => (
                <li key={r} className="flex gap-2"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-accent" aria-hidden />{r}</li>
              ))}
            </ul>
            <div className="overflow-x-auto">
              <table className="w-full text-xs tabular">
                <caption className="sr-only">Détail par numéro</caption>
                <thead className="text-muted">
                  <tr><th className="py-1 text-left font-medium">N°</th><th className="text-right font-medium">Sorties*</th>
                    <th className="text-right font-medium">Rang fréq.</th><th className="text-right font-medium">Retard</th>
                    <th className="text-right font-medium">Popularité</th></tr>
                </thead>
                <tbody>
                  {d.numbers.map((n) => (
                    <tr key={n.number} className="border-t border-border">
                      <td className="py-1 font-semibold">{n.number}</td><td className="text-right">{n.count}</td>
                      <td className="text-right">{n.freq_rank}</td><td className="text-right">{n.gap}</td>
                      <td className="text-right">×{n.popularity != null ? fmtNum(n.popularity) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-1 text-[11px] text-muted">* sur les 104 derniers tirages, à titre descriptif : ces chiffres n'ont pas servi à choisir la grille et ne prédisent rien.</p>
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
